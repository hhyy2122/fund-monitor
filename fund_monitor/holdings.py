"""
持仓数据抓取与行业映射模块
使用 iFind MCP 获取季报持仓和申万行业分类，确保数据一致性。
"""
import json
import logging
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

FUND_CODES = {
    # 原有 8 只
    "005911": "广发双擎升级混合A",
    "005827": "易方达蓝筹精选混合",
    "161005": "富国天惠成长混合A",
    "001975": "景顺长城环保优势股票",
    "163402": "兴全趋势投资混合(LOF)",
    "110022": "易方达消费行业股票",
    "519069": "汇添富价值精选混合A",
    "001410": "信达澳银新能源产业股票",
    # 新增头部主动股票基金
    "003095": "中欧医疗健康混合A",
    "320007": "诺安成长混合",
    "519674": "银河创新成长混合A",
    "519704": "交银先进制造混合A",
    "519702": "交银趋势优先混合A",
    "003834": "华夏能源革新股票A",
    "400015": "东方新能源汽车混合",
    "002190": "农银汇理新能源主题混合",
    "540008": "汇丰晋信低碳先锋股票",
    "519005": "海富通股票混合",
}

# 港股行业映射（iFind 对港股支持不完善时的回退）
HK_INDUSTRY_MAP = {
    "09987": "社会服务",   # 百胜中国
    "09988": "商贸零售",   # 阿里巴巴-W
    "06618": "医药生物",   # 京东健康
    "00700": "传媒",       # 腾讯控股
    "00883": "石油石化",   # 中国海洋石油
    "03690": "传媒",       # 美团-W
    "01810": "电子",       # 小米集团-W
    "02382": "食品饮料",   # 农夫山泉
    "09618": "商贸零售",   # 京东集团-SW
}

SW_STANDARD = {
    "农林牧渔", "基础化工", "钢铁", "有色金属", "电子", "家用电器",
    "食品饮料", "纺织服装", "轻工制造", "医药生物", "公用事业",
    "交通运输", "房地产", "商贸零售", "社会服务", "综合",
    "建筑材料", "建筑装饰", "电力设备", "国防军工", "计算机",
    "传媒", "通信", "银行", "非银金融", "汽车", "机械设备",
    "煤炭", "石油石化", "环保", "美容护理",
}


def _get_ifind_caller():
    """获取 iFind MCP 调用函数。"""
    skill_path = Path(__file__).parent.parent.parent / "Skill" / "ifind-finance-data-1.1.0"
    if str(skill_path) not in sys.path:
        sys.path.insert(0, str(skill_path))
    from call import call
    return call


def fetch_fund_nav_ifind(fund_code: str, fund_name: str,
                         report_date: str = "2026-03-31") -> float:
    """
    获取基金资产总值（亿元）。
    注意：部分基金 iFind 返回的"基金资产净值"仅为 A 份额，
    应使用"基金资产总值"作为分母计算全基金持仓占比。
    """
    call = _get_ifind_caller()
    query = f"{fund_name}({fund_code})在{report_date}的基金资产净值"
    result = call("fund", "get_fund_financials", {"query": query})
    if not result.get("ok"):
        logger.error(f"Failed to fetch NAV for {fund_code}")
        return 0.0

    try:
        content = result["data"]["result"]["content"][0]["text"]
        data = json.loads(content)
        answer = data["data"]["answer"]
        for line in answer.strip().split("\n"):
            if not line.startswith("|") or "---" in line or "证券代码" in line:
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 7:
                # parts[4]=基金资产净值, parts[5]=币种, parts[6]=基金资产总值
                try:
                    nav = float(parts[4]) if parts[4] else 0.0
                except ValueError:
                    nav = 0.0
                try:
                    total_assets = float(parts[6]) if parts[6] else 0.0
                except ValueError:
                    total_assets = 0.0
                # 如果资产总值明显大于净值（可能是多份额基金），使用资产总值
                if total_assets > nav * 1.2:
                    logger.info(f"{fund_code}: using total assets {total_assets:.2f} instead of NAV {nav:.2f}")
                    return total_assets
                return nav
    except (KeyError, json.JSONDecodeError, ValueError) as e:
        logger.error(f"Failed to parse NAV for {fund_code}: {e}")
    return 0.0


def fetch_holdings_ifind(fund_code: str, fund_name: str,
                         report_date: str = "2026-03-31") -> List[Dict]:
    """
    使用 iFind MCP 获取基金前十大重仓股。
    通过基金资产净值和持股市值计算每只股票的占比。
    """
    call = _get_ifind_caller()
    query = (f"{fund_name}({fund_code})在{report_date}披露报告中的"
             f"前十大重仓股名称、股票代码及重仓股市值占基金资产净值比")

    result = call("fund", "get_fund_portfolio", {"query": query})
    if not result.get("ok"):
        logger.error(f"iFind fetch failed for {fund_code}: {result}")
        return []

    try:
        content = result["data"]["result"]["content"][0]["text"]
        data = json.loads(content)
        answer = data["data"]["answer"]
    except (KeyError, json.JSONDecodeError) as e:
        logger.error(f"Failed to parse iFind response for {fund_code}: {e}")
        return []

    # 解析第一个表格：股票名称和代码
    holdings = []
    seen_codes = set()
    lines = answer.strip().split("\n")

    for line in lines:
        if not line.startswith("|") or "---" in line or "证券代码" in line:
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 23:
            continue

        for i in range(10):
            name_idx = 3 + i * 2
            code_idx = 4 + i * 2
            if code_idx >= len(parts):
                break
            name = parts[name_idx]
            code = parts[code_idx]
            if not code or not code.isdigit() or len(code) not in (5, 6):
                continue
            if code in seen_codes:
                continue
            seen_codes.add(code)
            holdings.append({
                "stock_code": code,
                "stock_name": name,
                "rank": i + 1,
            })

    # 解析第二个表格：持股市值（注意单位可能不统一）
    # 列结构：证券代码、证券简称、日期、第1名占比、第1名持股数量、第1名持股市值、第2名持股数量、第2名持股市值...
    header_line = None
    ratio_lines = []
    in_ratio_table = False
    for line in lines:
        if "重仓股市值占基金资产净值比" in line:
            in_ratio_table = True
            header_line = line
            continue
        if in_ratio_table:
            if line.startswith("|") and "---" not in line:
                ratio_lines.append(line)
            elif not line.strip():
                break

    # 从表头提取每列单位（亿元/万元）
    col_units = {}
    if header_line:
        header_parts = [p.strip() for p in header_line.split("|")]
        for idx, part in enumerate(header_parts):
            if "持股市值" in part and "排名" in part:
                if "亿元" in part:
                    col_units[idx] = 1.0
                elif "万元" in part:
                    col_units[idx] = 1e-4
                else:
                    col_units[idx] = 1.0

    for line in ratio_lines:
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 5:
            continue
        # parts[3]=日期, parts[4]=第1名占比, parts[5]=第1名持股数量, parts[6]=第1名持股市值
        # parts[7]=第2名持股数量, parts[8]=第2名持股市值, ...
        for i, h in enumerate(holdings):
            mv_idx = 6 + i * 2  # 持股市值列索引
            if mv_idx < len(parts):
                try:
                    value = float(parts[mv_idx])
                    unit = col_units.get(mv_idx, 1.0)
                    h["market_value"] = value * unit  # 统一为亿元
                except ValueError:
                    h["market_value"] = 0.0

    # 获取基金资产净值并计算占比
    nav = fetch_fund_nav_ifind(fund_code, fund_name, report_date)
    if nav > 0:
        for h in holdings:
            if "market_value" in h:
                h["ratio"] = h["market_value"] / nav * 100.0
            else:
                h["ratio"] = 0.0
    else:
        logger.warning(f"NAV not available for {fund_code}, using first ratio only")
        # 回退：使用第一个表格中的占比（仅第1名有效）
        for line in ratio_lines:
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 5 and holdings:
                try:
                    holdings[0]["ratio"] = float(parts[4])
                except ValueError:
                    holdings[0]["ratio"] = 0.0
        for h in holdings[1:]:
            h["ratio"] = 0.0

    holdings.sort(key=lambda x: -x["ratio"])
    logger.info(f"{fund_code}: fetched {len(holdings)} holdings from iFind, "
                f"weight_sum={sum(h['ratio'] for h in holdings):.2f}%")
    return holdings


def fetch_industries_ifind(stock_codes: List[str]) -> Dict[str, str]:
    """批量查询股票申万一级行业。"""
    call = _get_ifind_caller()
    mapping = {}

    # 过滤港股，单独处理
    a_share_codes = [c for c in stock_codes if len(c) == 6]

    batch_size = 15
    for i in range(0, len(a_share_codes), batch_size):
        batch = a_share_codes[i:i + batch_size]
        codes_str = ",".join(batch)
        query = f"{codes_str}所属申万一级行业"

        try:
            result = call("stock", "get_stock_info", {"query": query})
            if result.get("ok"):
                content = result["data"]["result"]["content"][0]["text"]
                data = json.loads(content)
                answer = data["data"]["answer"]
                for line in answer.strip().split("\n"):
                    if "|" not in line or "---" in line or "证券代码" in line:
                        continue
                    parts = [p.strip() for p in line.split("|")]
                    if len(parts) >= 4:
                        code_with_mkt = parts[1]
                        code = code_with_mkt.split(".")[0]
                        industry = parts[3]
                        if industry in SW_STANDARD:
                            mapping[code] = industry
        except Exception as e:
            logger.warning(f"Failed to fetch industries for batch {batch}: {e}")

        time.sleep(0.3)

    return mapping


def map_holdings_to_industry(holdings: List[Dict],
                             industry_map: Dict[str, str]) -> List[Dict]:
    """为持仓列表添加申万一级行业字段。"""
    for h in holdings:
        code = h["stock_code"]
        if code in HK_INDUSTRY_MAP:
            h["industry"] = HK_INDUSTRY_MAP[code]
        else:
            h["industry"] = industry_map.get(code, "未知")
    return holdings


def calculate_industry_distribution(holdings: List[Dict],
                                    top_n: Optional[int] = None) -> Dict:
    """计算行业分布。"""
    if top_n is not None:
        holdings = holdings[:top_n]

    dist = {}
    total = 0.0
    unknown_weight = 0.0

    for h in holdings:
        ind = h.get("industry", "未知")
        ratio = h["ratio"]
        dist[ind] = dist.get(ind, 0.0) + ratio
        total += ratio
        if ind == "未知":
            unknown_weight += ratio

    known_dist = {k: v for k, v in dist.items() if k != "未知"}
    known_total = sum(known_dist.values())
    dist_norm = {k: v / known_total * 100.0 for k, v in known_dist.items()} if known_total > 0 else {}

    return {
        "raw": dist,
        "normalized": dist_norm,
        "total_weight": total,
        "known_weight": known_total,
        "unknown_weight": unknown_weight,
        "n_holdings": len(holdings),
    }


def fetch_all_holdings(out_dir: str, use_cache: bool = True,
                       report_dates: Optional[List[str]] = None) -> Dict:
    """
    使用 iFind 抓取所有基金持仓并映射行业。
    支持多个报告期，默认 ["2026-03-31", "2026-06-30", "2026-09-30"]。
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if report_dates is None:
        report_dates = ["2026-03-31", "2026-06-30", "2026-09-30"]

    cache_key = "_".join([d.replace("-", "") for d in report_dates])
    cache_path = out_dir / f"holdings_{cache_key}.json"

    if use_cache and cache_path.exists():
        with open(cache_path, encoding="utf-8") as f:
            return json.load(f)

    all_data = {}

    # 先获取所有持仓（多报告期）
    for code, name in FUND_CODES.items():
        logger.info(f"Fetching holdings for {code} {name}")
        all_data[code] = {"fund_name": name, "quarters": {}}

        for report_date in report_dates:
            try:
                holdings = fetch_holdings_ifind(code, name, report_date)
                all_data[code]["quarters"][report_date] = {
                    "holdings": holdings,
                }
                time.sleep(0.5)
            except Exception as e:
                logger.error(f"Failed to fetch {code} at {report_date}: {e}")

    # 批量查询行业
    all_codes = []
    for data in all_data.values():
        for q in data["quarters"].values():
            all_codes.extend([h["stock_code"] for h in q["holdings"]])
    all_codes = list(set(all_codes))

    logger.info(f"Fetching industries for {len(all_codes)} stocks...")
    industry_map = fetch_industries_ifind(all_codes)

    # 映射行业并计算分布
    for code, data in all_data.items():
        for report_date, q in data["quarters"].items():
            holdings = map_holdings_to_industry(q["holdings"], industry_map)
            q["distribution_full"] = calculate_industry_distribution(holdings)
            q["distribution_top10"] = calculate_industry_distribution(holdings, top_n=10)

    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(all_data, f, ensure_ascii=False, indent=2)
    logger.info(f"Saved holdings to {cache_path}")
    return all_data
