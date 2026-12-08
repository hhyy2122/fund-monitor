"""
行业数据本地存储机制
支持缓存、增量更新和过期策略。
"""
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional, Tuple

import pandas as pd

logger = logging.getLogger(__name__)


class IndexDataStore:
    """申万行业指数数据本地存储"""

    def __init__(self, store_dir: Optional[str] = None,
                 max_age_hours: int = 24):
        """
        参数：
            store_dir: 存储目录，默认为项目 data 目录
            max_age_hours: 缓存最大有效期（小时）
        """
        if store_dir is None:
            store_dir = Path(__file__).parent.parent / "data"
        self.store_dir = Path(store_dir)
        self.store_dir.mkdir(parents=True, exist_ok=True)

        self.cache_path = self.store_dir / "sw_index_returns.parquet"
        self.meta_path = self.store_dir / "sw_index_meta.json"
        self.max_age = timedelta(hours=max_age_hours)

    def _is_cache_valid(self) -> bool:
        """检查缓存是否有效"""
        if not self.cache_path.exists():
            return False

        mtime = datetime.fromtimestamp(self.cache_path.stat().st_mtime)
        return datetime.now() - mtime < self.max_age

    def _load_cache(self) -> Optional[pd.DataFrame]:
        """加载缓存数据"""
        try:
            df = pd.read_parquet(self.cache_path)
            logger.info(f"Loaded index data from cache: {len(df)} days, "
                        f"{df.index[0]} ~ {df.index[-1]}")
            return df
        except Exception as e:
            logger.warning(f"Failed to load cache: {e}")
            return None

    def _save_cache(self, df: pd.DataFrame):
        """保存缓存数据"""
        try:
            df.to_parquet(self.cache_path)
            logger.info(f"Saved index data to cache: {self.cache_path}")
        except Exception as e:
            logger.warning(f"Failed to save cache: {e}")

    def get_data(self, force_refresh: bool = False) -> pd.DataFrame:
        """
        获取行业指数数据，优先使用缓存。

        参数：
            force_refresh: 强制刷新缓存
        """
        if not force_refresh and self._is_cache_valid():
            cached = self._load_cache()
            if cached is not None:
                return cached

        logger.info("Cache miss or expired, fetching from AKShare...")
        from fund_monitor.data_loader import load_sw_index_akshare, SW_NAMES

        index_returns = pd.DataFrame()
        for code in SW_NAMES:
            series = load_sw_index_akshare(code)
            if not series.empty:
                if index_returns.empty:
                    index_returns = series.to_frame()
                else:
                    index_returns[code] = series

        index_returns = index_returns.sort_index()
        index_returns = index_returns.dropna()

        if not index_returns.empty:
            self._save_cache(index_returns)

        return index_returns

    def update_incremental(self) -> pd.DataFrame:
        """
        增量更新：只下载缓存最新日期之后的数据。
        """
        cached = self._load_cache()

        if cached is None or cached.empty:
            logger.info("No cache found, performing full download...")
            return self.get_data(force_refresh=True)

        last_date = cached.index[-1]
        logger.info(f"Incremental update from {last_date}...")

        from fund_monitor.data_loader import load_sw_index_akshare

        new_data = pd.DataFrame()
        for code in cached.columns:
            series = load_sw_index_akshare(code)
            if not series.empty:
                # 只保留新日期
                new_series = series[series.index > last_date]
                if not new_series.empty:
                    if new_data.empty:
                        new_data = new_series.to_frame()
                    else:
                        new_data[code] = new_series

        if new_data.empty:
            logger.info("No new data available")
            return cached

        # 合并数据
        combined = pd.concat([cached, new_data])
        combined = combined[~combined.index.duplicated(keep="last")]
        combined = combined.sort_index()
        combined = combined.dropna()

        self._save_cache(combined)
        logger.info(f"Incremental update complete: {len(new_data)} new days, "
                    f"total {len(combined)} days")
        return combined

    def get_info(self) -> Dict:
        """获取缓存信息"""
        info = {
            "cache_path": str(self.cache_path),
            "cache_exists": self.cache_path.exists(),
            "is_valid": self._is_cache_valid(),
        }

        if self.cache_path.exists():
            mtime = datetime.fromtimestamp(self.cache_path.stat().st_mtime)
            info["last_modified"] = mtime.strftime("%Y-%m-%d %H:%M:%S")
            info["age_hours"] = round((datetime.now() - mtime).total_seconds() / 3600, 1)

            cached = self._load_cache()
            if cached is not None:
                info["date_range"] = f"{cached.index[0]} ~ {cached.index[-1]}"
                info["total_days"] = len(cached)
                info["n_industries"] = len(cached.columns)

        return info

    def clear(self):
        """清除缓存"""
        if self.cache_path.exists():
            self.cache_path.unlink()
            logger.info("Cache cleared")


class FundDataStore:
    """基金净值数据本地存储"""

    def __init__(self, store_dir: Optional[str] = None,
                 max_age_hours: int = 24):
        if store_dir is None:
            store_dir = Path(__file__).parent.parent / "data"
        self.store_dir = Path(store_dir)
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self.max_age = timedelta(hours=max_age_hours)

    def _get_cache_path(self, fund_code: str) -> Path:
        code = fund_code.replace(".OF", "")
        return self.store_dir / f"fund_nav_{code}.parquet"

    def get_data(self, fund_code: str, force_refresh: bool = False) -> pd.Series:
        """获取基金净值数据，优先使用缓存"""
        cache_path = self._get_cache_path(fund_code)

        if not force_refresh and cache_path.exists():
            mtime = datetime.fromtimestamp(cache_path.stat().st_mtime)
            if datetime.now() - mtime < self.max_age:
                try:
                    df = pd.read_parquet(cache_path)
                    series = df.iloc[:, 0]
                    logger.info(f"Loaded {fund_code} from cache: {len(series)} days")
                    return series
                except Exception as e:
                    logger.warning(f"Failed to load cache for {fund_code}: {e}")

        logger.info(f"Fetching {fund_code} from AKShare...")
        from fund_monitor.data_loader import load_fund_nav_akshare

        series = load_fund_nav_akshare(fund_code)
        if not series.empty:
            try:
                series.to_frame().to_parquet(cache_path)
                logger.info(f"Saved {fund_code} to cache")
            except Exception as e:
                logger.warning(f"Failed to save cache for {fund_code}: {e}")

        return series

    def update_incremental(self, fund_code: str) -> pd.Series:
        """增量更新基金数据"""
        cache_path = self._get_cache_path(fund_code)

        cached = None
        if cache_path.exists():
            try:
                df = pd.read_parquet(cache_path)
                cached = df.iloc[:, 0]
            except Exception:
                pass

        if cached is None or cached.empty:
            return self.get_data(fund_code, force_refresh=True)

        last_date = cached.index[-1]
        logger.info(f"Incremental update {fund_code} from {last_date}...")

        from fund_monitor.data_loader import load_fund_nav_akshare
        series = load_fund_nav_akshare(fund_code)

        if series.empty:
            return cached

        new_data = series[series.index > last_date]
        if new_data.empty:
            logger.info("No new data")
            return cached

        combined = pd.concat([cached, new_data])
        combined = combined[~combined.index.duplicated(keep="last")]
        combined = combined.sort_index()

        try:
            combined.to_frame().to_parquet(cache_path)
            logger.info(f"Updated {fund_code}: {len(new_data)} new days")
        except Exception as e:
            logger.warning(f"Failed to save cache: {e}")

        return combined
