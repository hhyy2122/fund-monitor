"""
单基金调仓分析核心模块
提供对任意基金的完整调仓分析功能。
"""
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from fund_monitor.data_loader import load_fund_nav_akshare, load_sw_index_akshare, FUND_NAMES, SW_NAMES
from fund_monitor.holdings import fetch_holdings_ifind, fetch_fund_nav_ifind, map_holdings_to_industry, calculate_industry_distribution, fetch_industries_ifind
from fund_monitor.models import rolling_constrained_wls, kalman_filter
from fund_monitor.validation import find_weights_at_date, weights_to_dict
from fund_monitor.rebalance import (
    identify_estimated_rebalance,
    evaluate_nav_tracking,
    evaluate_sensitivity_change,
    evaluate_out_of_sample,
)

logger = logging.getLogger(__name__)


@dataclass
class FundAnalysisResult:
    """单基金分析结果"""
    fund_code: str
    fund_name: str
    analysis_date: str
    date_range: Tuple[str, str]
    total_days: int

    # 最新行业暴露
    latest_wls_weights: Dict[str, float] = field(default_factory=dict)
    latest_kf_weights: Dict[str, float] = field(default_factory=dict)

    # 近期调仓
    recent_rebalance: List[Dict] = field(default_factory=list)

    # 显著调仓预警
    significant_rebalance: List[Dict] = field(default_factory=list)

    # 验证指标
    nav_tracking: Dict = field(default_factory=dict)
    sensitivity_validation: List[Dict] = field(default_factory=list)
    out_of_sample: Dict = field(default_factory=dict)

    # 历史权重路径（用于绘图）
    wls_history: List[Dict] = field(default_factory=list)
    kf_history: List[Dict] = field(default_factory=list)

    # 真实持仓（如果有）
    true_holdings: Dict = field(default_factory=dict)

    def to_dict(self) -> Dict:
        return {
            "fund_code": self.fund_code,
            "fund_name": self.fund_name,
            "analysis_date": self.analysis_date,
            "date_range": self.date_range,
            "total_days": self.total_days,
            "latest_wls_weights": self.latest_wls_weights,
            "latest_kf_weights": self.latest_kf_weights,
            "recent_rebalance": self.recent_rebalance,
            "significant_rebalance": self.significant_rebalance,
            "nav_tracking": self.nav_tracking,
            "sensitivity_validation": self.sensitivity_validation,
            "out_of_sample": self.out_of_sample,
            "true_holdings": self.true_holdings,
        }


class FundAnalyzer:
    """单基金调仓分析器"""

    def __init__(self, data_dir: Optional[str] = None,
                 use_cache: bool = True):
        self.data_dir = Path(data_dir) if data_dir else Path(__file__).parent.parent / "data"
        self._index_returns = None
        self._index_meta = None
        self._index_store = None
        self._fund_store = None
        self.use_cache = use_cache

    @property
    def index_store(self):
        if self._index_store is None:
            from fund_monitor.storage import IndexDataStore
            self._index_store = IndexDataStore(self.data_dir)
        return self._index_store

    @property
    def fund_store(self):
        if self._fund_store is None:
            from fund_monitor.storage import FundDataStore
            self._fund_store = FundDataStore(self.data_dir)
        return self._fund_store

    def _load_index_data(self, force_refresh: bool = False) -> Tuple[pd.DataFrame, Dict]:
        """加载申万行业指数数据（带缓存）"""
        if self._index_returns is not None and not force_refresh:
            return self._index_returns, self._index_meta

        if self.use_cache:
            logger.info("Loading SW industry index data from cache...")
            index_returns = self.index_store.get_data(force_refresh=force_refresh)
        else:
            logger.info("Loading SW industry index data from AKShare...")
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

        self._index_returns = index_returns
        self._index_meta = {c: SW_NAMES.get(c, c) for c in index_returns.columns}
        logger.info(f"Loaded {len(index_returns)} days of index data")
        return self._index_returns, self._index_meta

    def analyze(self,
                fund_code: str,
                fund_name: Optional[str] = None,
                start_date: str = "2023-01-01",
                window: int = 60,
                half_life: float = 30.0,
                stock_cap: float = 0.95,
                rebalance_threshold: float = 2.0,
                fetch_holdings: bool = True,
                report_dates: Optional[List[str]] = None) -> FundAnalysisResult:
        """
        对单只基金进行完整调仓分析。

        参数：
            fund_code: 基金代码，如 "005911" 或 "005911.OF"
            fund_name: 基金名称，如不提供则使用内置映射
            start_date: 数据起始日期
            window: WLS 滚动窗口
            half_life: 时间衰减半衰期
            stock_cap: 股票仓位上限
            rebalance_threshold: 显著调仓阈值（%）
            fetch_holdings: 是否获取真实持仓用于验证
            report_dates: 用于对比的报告期列表，如 ["2026-06-30", "2026-09-30"]
        """
        # 标准化基金代码
        if not fund_code.endswith(".OF"):
            fund_code_of = f"{fund_code}.OF"
        else:
            fund_code_of = fund_code
            fund_code = fund_code.replace(".OF", "")

        if fund_name is None:
            fund_name = FUND_NAMES.get(fund_code_of, fund_code)

        logger.info(f"Analyzing {fund_name} ({fund_code_of})...")

        # 1. 加载数据
        index_returns, index_meta = self._load_index_data()
        if self.use_cache:
            fund_returns = self.fund_store.get_data(fund_code_of)
        else:
            fund_returns = load_fund_nav_akshare(fund_code_of, start_date=start_date)

        if fund_returns.empty:
            raise ValueError(f"No data found for fund {fund_code_of}")

        # 对齐日期
        common_dates = fund_returns.index.intersection(index_returns.index)
        fund_returns = fund_returns.loc[common_dates]
        index_returns = index_returns.loc[common_dates]

        # 去除 NaN
        valid = fund_returns.notna() & index_returns.notna().all(axis=1)
        fund_returns = fund_returns.loc[valid]
        index_returns = index_returns.loc[valid]

        dates = [d.strftime("%Y-%m-%d") for d in fund_returns.index]
        index_names = [index_meta[c] for c in index_returns.columns]

        logger.info(f"Data range: {dates[0]} ~ {dates[-1]}, {len(dates)} days")

        # 2. 运行模型
        y = fund_returns.values
        X = index_returns.values

        logger.info("Running constrained WLS...")
        wls_history = rolling_constrained_wls(
            y, X, dates, window=window, half_life=half_life,
            stock_cap=stock_cap, ridge_lambda=1e-4
        )

        logger.info("Running Kalman filter...")
        kf_history = kalman_filter(
            y, X, dates, Q_diag=1e-4, R_val=1e-4, stock_cap=stock_cap
        )

        # 3. 最新行业暴露
        wls_latest = wls_history[-1]["weights"] if wls_history else np.zeros(len(index_names))
        kf_latest = kf_history[-1]["weights"] if kf_history else np.zeros(len(index_names))

        latest_wls_weights = weights_to_dict(wls_latest, index_names)
        latest_kf_weights = weights_to_dict(kf_latest, index_names)

        # 4. 近期调仓分析（最近 20 个交易日）
        recent_days = min(20, len(wls_history))
        if recent_days > 0:
            wls_recent_start = wls_history[-recent_days]["weights"]
            wls_recent_end = wls_history[-1]["weights"]
            kf_recent_start = kf_history[-recent_days]["weights"]
            kf_recent_end = kf_history[-1]["weights"]

            wls_recent_start_dict = weights_to_dict(wls_recent_start, index_names)
            wls_recent_end_dict = weights_to_dict(wls_recent_end, index_names)
            kf_recent_start_dict = weights_to_dict(kf_recent_start, index_names)
            kf_recent_end_dict = weights_to_dict(kf_recent_end, index_names)

            recent_rebalance = []
            for ind in index_names:
                wls_chg = wls_recent_end_dict.get(ind, 0) - wls_recent_start_dict.get(ind, 0)
                kf_chg = kf_recent_end_dict.get(ind, 0) - kf_recent_start_dict.get(ind, 0)

                if abs(wls_chg) >= 1.0 or abs(kf_chg) >= 1.0:
                    recent_rebalance.append({
                        "industry": ind,
                        "wls_change": round(wls_chg, 2),
                        "kf_change": round(kf_chg, 2),
                        "direction": "加仓" if wls_chg > 0 else "减仓",
                    })

            recent_rebalance.sort(key=lambda x: -abs(x["wls_change"]))
        else:
            recent_rebalance = []

        # 5. 显著调仓预警（最近 5 日）
        alert_days = min(5, len(wls_history))
        significant_rebalance = []
        if alert_days > 0:
            wls_alert_start = weights_to_dict(wls_history[-alert_days]["weights"], index_names)
            wls_alert_end = weights_to_dict(wls_history[-1]["weights"], index_names)

            for ind in index_names:
                chg = wls_alert_end.get(ind, 0) - wls_alert_start.get(ind, 0)
                if abs(chg) >= rebalance_threshold:
                    significant_rebalance.append({
                        "industry": ind,
                        "change": round(chg, 2),
                        "direction": "加仓" if chg > 0 else "减仓",
                        "current_weight": round(wls_alert_end.get(ind, 0), 2),
                    })

            significant_rebalance.sort(key=lambda x: -abs(x["change"]))

        # 6. 验证指标
        latest_weights_dict = weights_to_dict(wls_latest, index_names)
        nav_tracking = evaluate_nav_tracking(
            latest_weights_dict, fund_returns, index_returns, index_meta
        )

        # 敏感性验证（如果有报告期数据）
        sensitivity_validation = []
        out_of_sample = {}
        true_holdings = {}

        if report_dates and len(report_dates) >= 2:
            q1_date, q2_date = report_dates[0], report_dates[1]
            wls_q1 = find_weights_at_date(wls_history, q1_date)
            wls_q2 = find_weights_at_date(wls_history, q2_date)

            if wls_q1 is not None and wls_q2 is not None:
                wls_q1_dict = weights_to_dict(wls_q1, index_names)
                wls_q2_dict = weights_to_dict(wls_q2, index_names)

                sensitivity_validation = evaluate_sensitivity_change(
                    wls_q1_dict, wls_q2_dict, fund_returns, index_returns,
                    index_meta, q1_date, q2_date
                )

                out_of_sample = evaluate_out_of_sample(
                    wls_q2_dict, fund_returns, index_returns, index_meta, q2_date
                )

        # 7. 获取真实持仓（可选）
        if fetch_holdings:
            try:
                logger.info("Fetching true holdings from iFind...")
                holdings = fetch_holdings_ifind(fund_code, fund_name, report_date=report_dates[-1] if report_dates else "2026-09-30")
                if holdings:
                    industry_map = fetch_industries_ifind([h["stock_code"] for h in holdings])
                    holdings = map_holdings_to_industry(holdings, industry_map)
                    true_holdings = {
                        "holdings": holdings,
                        "distribution": calculate_industry_distribution(holdings, top_n=10),
                    }
            except Exception as e:
                logger.warning(f"Failed to fetch holdings: {e}")

        return FundAnalysisResult(
            fund_code=fund_code_of,
            fund_name=fund_name,
            analysis_date=datetime.now().strftime("%Y-%m-%d %H:%M"),
            date_range=(dates[0], dates[-1]),
            total_days=len(dates),
            latest_wls_weights=latest_wls_weights,
            latest_kf_weights=latest_kf_weights,
            recent_rebalance=recent_rebalance,
            significant_rebalance=significant_rebalance,
            nav_tracking=nav_tracking,
            sensitivity_validation=sensitivity_validation,
            out_of_sample=out_of_sample,
            wls_history=[{"date": h["date"], "weights": h["weights"].tolist()} for h in wls_history],
            kf_history=[{"date": h["date"], "weights": h["weights"].tolist()} for h in kf_history],
            true_holdings=true_holdings,
        )
