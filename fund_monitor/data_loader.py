"""
数据加载与清洗模块
从 Excel 加载基金净值和申万行业指数，计算日收益率并严格对齐。
"""
import json
import logging
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

FUND_NAMES = {
    # 原有 8 只
    "005911.OF": "广发双擎升级混合A",
    "005827.OF": "易方达蓝筹精选混合",
    "161005.OF": "富国天惠成长混合A",
    "001975.OF": "景顺长城环保优势股票",
    "163402.OF": "兴全趋势投资混合(LOF)",
    "110022.OF": "易方达消费行业股票",
    "519069.OF": "汇添富价值精选混合A",
    "001410.OF": "信达澳银新能源产业股票",
    # 新增头部主动股票基金
    "003095.OF": "中欧医疗健康混合A",
    "320007.OF": "诺安成长混合",
    "519674.OF": "银河创新成长混合A",
    "519704.OF": "交银先进制造混合A",
    "519702.OF": "交银趋势优先混合A",
    "003834.OF": "华夏能源革新股票A",
    "400015.OF": "东方新能源汽车混合",
    "002190.OF": "农银汇理新能源主题混合",
    "540008.OF": "汇丰晋信低碳先锋股票",
    "519005.OF": "海富通股票混合",
}

SW_NAMES = {
    "801010.SWI": "农林牧渔", "801030.SWI": "基础化工", "801040.SWI": "钢铁",
    "801050.SWI": "有色金属", "801080.SWI": "电子", "801110.SWI": "家用电器",
    "801120.SWI": "食品饮料", "801130.SWI": "纺织服装", "801140.SWI": "轻工制造",
    "801150.SWI": "医药生物", "801160.SWI": "公用事业", "801170.SWI": "交通运输",
    "801180.SWI": "房地产", "801200.SWI": "商贸零售", "801210.SWI": "社会服务",
    "801230.SWI": "综合", "801710.SWI": "建筑材料", "801720.SWI": "建筑装饰",
    "801730.SWI": "电力设备", "801740.SWI": "国防军工", "801750.SWI": "计算机",
    "801760.SWI": "传媒", "801770.SWI": "通信", "801780.SWI": "银行",
    "801790.SWI": "非银金融", "801880.SWI": "汽车", "801890.SWI": "机械设备",
    "801950.SWI": "煤炭", "801960.SWI": "石油石化", "801970.SWI": "环保",
    "801980.SWI": "美容护理",
}


def load_excel_panel(path: str, sheet_idx: int = 1) -> pd.DataFrame:
    """
    加载 Excel 面板数据。
    格式：第2行代码，第3行名称，第4行字段，第5行起为日期+数值。
    """
    raw = pd.read_excel(path, sheet_name=sheet_idx, header=None)
    codes = raw.iloc[1, 1:].dropna().tolist()
    dates = pd.to_datetime(raw.iloc[4:, 0], errors="coerce")
    values = raw.iloc[4:, 1:1 + len(codes)].apply(pd.to_numeric, errors="coerce")

    valid = dates.notna()
    dates = dates[valid]
    values = values.loc[valid]

    df = pd.DataFrame(values.values, index=dates, columns=codes)
    df = df.sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df


def compute_returns(prices: pd.DataFrame) -> pd.DataFrame:
    """计算日收益率，过滤极端值和缺失。"""
    returns = prices.pct_change(fill_method=None)
    returns = returns.replace([np.inf, -np.inf], np.nan)
    return returns


def load_fund_nav_akshare(fund_code: str, start_date: str = "2023-01-01") -> pd.Series:
    """
    通过 AKShare 获取基金单位净值走势，返回日收益率 Series。
    注意：使用单位净值（非复权），日增长率已包含分红影响。
    """
    import akshare as ak
    code = fund_code.replace(".OF", "")
    try:
        df = ak.fund_open_fund_info_em(symbol=code, indicator="单位净值走势")
        df["净值日期"] = pd.to_datetime(df["净值日期"])
        df = df.set_index("净值日期").sort_index()
        df = df[df.index >= start_date]
        # 日增长率是百分比，转换为小数
        returns = df["日增长率"] / 100.0
        returns.name = fund_code
        return returns
    except Exception as e:
        logger.error(f"Failed to load {fund_code} from AKShare: {e}")
        return pd.Series(dtype=float, name=fund_code)


def load_sw_index_akshare(index_code: str, start_date: str = "2023-01-01") -> pd.Series:
    """
    通过 AKShare 获取申万行业指数收盘价，返回日收益率 Series。
    """
    import akshare as ak
    code = index_code.replace(".SWI", "")
    try:
        df = ak.index_hist_sw(symbol=code)
        df["日期"] = pd.to_datetime(df["日期"])
        df = df.set_index("日期").sort_index()
        df = df[df.index >= start_date]
        returns = df["收盘"].pct_change(fill_method=None)
        returns.name = index_code
        return returns
    except Exception as e:
        logger.error(f"Failed to load {index_code} from AKShare: {e}")
        return pd.Series(dtype=float, name=index_code)


def load_and_align(data_dir: str) -> Tuple[pd.DataFrame, pd.DataFrame, Dict, Dict]:
    """
    加载并对齐基金净值与行业指数收益率。
    返回：fund_returns, index_returns, fund_meta, index_meta
    """
    data_dir = Path(data_dir)

    fund_prices = load_excel_panel(data_dir / "fund_nav.xlsx")
    index_prices = load_excel_panel(data_dir / "sw_index.xlsx")

    fund_returns = compute_returns(fund_prices)
    index_returns = compute_returns(index_prices)

    # 通过 AKShare 扩展所有基金净值数据（Excel 数据只到 2026-06-09）
    excel_fund_end = fund_returns.index.max()
    logger.info(f"Excel fund data ends at {excel_fund_end}, extending with AKShare...")
    for code in FUND_NAMES:
        series = load_fund_nav_akshare(code)
        if not series.empty:
            if code not in fund_returns.columns:
                fund_returns[code] = series
            else:
                # 只保留 Excel 数据之后的新日期，按列更新避免产生 NaN
                new_data = series[series.index > excel_fund_end]
                if not new_data.empty:
                    fund_returns = fund_returns.reindex(fund_returns.index.union(new_data.index))
                    fund_returns.loc[new_data.index, code] = new_data

    fund_returns = fund_returns.sort_index()

    # 通过 AKShare 扩展行业指数数据（Excel 数据只到 2026-06-09）
    excel_index_end = index_returns.index.max()
    logger.info(f"Excel index data ends at {excel_index_end}, extending with AKShare...")
    for code in index_returns.columns:
        series = load_sw_index_akshare(code)
        if not series.empty:
            # 只保留 Excel 数据之后的新日期，按列更新避免产生 NaN
            new_data = series[series.index > excel_index_end]
            if not new_data.empty:
                index_returns = index_returns.reindex(index_returns.index.union(new_data.index))
                index_returns.loc[new_data.index, code] = new_data

    index_returns = index_returns.sort_index()

    # 只保留共同交易日，且所有行业指数都有数据
    common_dates = fund_returns.index.intersection(index_returns.index)
    fund_returns = fund_returns.loc[common_dates]
    index_returns = index_returns.loc[common_dates]

    # 对每列单独处理缺失值：仅保留该列有数据的日期
    # 但为了保证矩阵运算，我们要求所有基金和行业在共同日期上都有数据
    valid_dates = fund_returns.notna().all(axis=1) & index_returns.notna().all(axis=1)
    fund_returns = fund_returns.loc[valid_dates]
    index_returns = index_returns.loc[valid_dates]

    fund_meta = {c: FUND_NAMES.get(c, c) for c in fund_returns.columns}
    index_meta = {c: SW_NAMES.get(c, c) for c in index_returns.columns}

    logger.info(f"Aligned data: {len(fund_returns)} days, "
                f"{fund_returns.shape[1]} funds, {index_returns.shape[1]} industries")
    logger.info(f"Date range: {fund_returns.index[0]} ~ {fund_returns.index[-1]}")

    return fund_returns, index_returns, fund_meta, index_meta


def save_clean_json(fund_returns: pd.DataFrame, index_returns: pd.DataFrame,
                    fund_meta: Dict, index_meta: Dict, out_dir: str):
    """保存清洗后的数据供检查。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    payload = {
        "dates": [d.strftime("%Y-%m-%d") for d in fund_returns.index],
        "funds": {
            code: {
                "name": fund_meta[code],
                "returns": fund_returns[code].tolist(),
            } for code in fund_returns.columns
        },
        "industries": {
            code: {
                "name": index_meta[code],
                "returns": index_returns[code].tolist(),
            } for code in index_returns.columns
        },
    }
    with open(out_dir / "clean_data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    logger.info(f"Saved clean data to {out_dir / 'clean_data.json'}")
