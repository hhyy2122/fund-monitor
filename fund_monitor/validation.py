"""
无前视偏差验证模块
所有验证严格使用报告期当日或之前的估计值。
"""
import logging
from typing import Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

SW_INDUSTRIES = [
    "农林牧渔", "基础化工", "钢铁", "有色金属", "电子", "家用电器",
    "食品饮料", "纺织服装", "轻工制造", "医药生物", "公用事业",
    "交通运输", "房地产", "商贸零售", "社会服务", "综合",
    "建筑材料", "建筑装饰", "电力设备", "国防军工", "计算机",
    "传媒", "通信", "银行", "非银金融", "汽车", "机械设备",
    "煤炭", "石油石化", "环保", "美容护理",
]


def find_weights_at_date(history: List[Dict], target_date: str) -> Optional[np.ndarray]:
    """
    在历史记录中找到 <= target_date 的最新权重。
    严格避免使用报告期之后的信息。
    """
    closest = None
    for h in history:
        if h["date"] <= target_date:
            closest = h["weights"]
        else:
            break
    return closest


def weights_to_dict(weights: np.ndarray, industry_names: List[str]) -> Dict[str, float]:
    """将权重数组转为行业名字典（百分比）。"""
    return {name: float(w * 100) for name, w in zip(industry_names, weights)}


def mae_symmetric(true_dist: Dict[str, float], est_dist: Dict[str, float],
                  industries: List[str]) -> float:
    """对称 MAE：对所有指定行业计算 |true - est| 的平均值。"""
    errors = [abs(true_dist.get(ind, 0.0) - est_dist.get(ind, 0.0)) for ind in industries]
    return float(np.mean(errors)) if errors else 0.0


def mae_normalized(true_norm: Dict[str, float], est_dist: Dict[str, float],
                   industries: List[str]) -> float:
    """归一化对称 MAE：估计分布也归一化到 100% 后计算。"""
    est_total = sum(est_dist.values())
    est_norm = {k: v / est_total * 100.0 for k, v in est_dist.items()} if est_total > 0 else {}
    return mae_symmetric(true_norm, est_norm, industries)


def mae_subset(true_dist: Dict[str, float], est_dist: Dict[str, float],
               normalize: bool = False) -> Tuple[float, int, int, float, float]:
    """
    子集 MAE：只计算真实持仓中出现的行业。
    返回：(mae, missed_count, n_true, missed_weight, over_est_weight)
    """
    if normalize:
        est_total = sum(est_dist.values())
        est_dist = {k: v / est_total * 100.0 for k, v in est_dist.items()} if est_total > 0 else {}

    total_err = 0.0
    n = 0
    missed = 0
    missed_weight = 0.0

    for ind, tw in true_dist.items():
        if ind == "未知":
            continue
        ew = est_dist.get(ind, 0.0)
        total_err += abs(tw - ew)
        n += 1
        if ew == 0 and tw > 0:
            missed += 1
            missed_weight += tw

    true_inds = set(true_dist.keys()) - {"未知"}
    over_est_weight = sum(ew for ind, ew in est_dist.items()
                          if ew > 0 and ind not in true_inds)

    mae = total_err / n if n > 0 else 0.0
    return mae, missed, n, missed_weight, over_est_weight


def top_k_overlap(true_dist: Dict[str, float], est_dist: Dict[str, float],
                  k: int = 5) -> Tuple[int, List[str]]:
    """计算真实 Top-K 与估计 Top-K 的重叠数。"""
    true_top = sorted(true_dist.items(), key=lambda x: -x[1])[:k]
    est_top = sorted(est_dist.items(), key=lambda x: -x[1])[:k]
    true_set = {x[0] for x in true_top}
    est_set = {x[0] for x in est_top}
    overlap = true_set & est_set
    return len(overlap), sorted(overlap)


def direction_accuracy(true_q1: Dict[str, float], true_q2: Dict[str, float],
                       est_q1: Dict[str, float], est_q2: Dict[str, float],
                       threshold: float = 1.0) -> Dict:
    """
    方向判断准确率：比较两个报告期之间的行业权重变化方向。
    只考虑真实变化幅度超过 threshold 的行业。
    """
    industries = set(true_q1.keys()) | set(true_q2.keys())
    industries.discard("未知")

    correct = 0
    total = 0
    details = []

    for ind in industries:
        true_chg = true_q2.get(ind, 0.0) - true_q1.get(ind, 0.0)
        est_chg = est_q2.get(ind, 0.0) - est_q1.get(ind, 0.0)

        if abs(true_chg) < threshold:
            continue

        total += 1
        is_correct = (true_chg > 0 and est_chg > 0) or (true_chg < 0 and est_chg < 0)
        if is_correct:
            correct += 1

        details.append({
            "industry": ind,
            "true_change": round(true_chg, 2),
            "est_change": round(est_chg, 2),
            "correct": is_correct,
        })

    accuracy = correct / total if total > 0 else None
    return {
        "accuracy": accuracy,
        "correct": correct,
        "total": total,
        "details": details,
    }


def validate_single_fund(fund_code: str,
                         true_dist_raw: Dict[str, float],
                         true_dist_norm: Dict[str, float],
                         est_weights: Optional[np.ndarray],
                         industry_names: List[str],
                         label: str = "") -> Dict:
    """对单只基金的单一时点进行完整验证。"""
    if est_weights is None:
        return {"label": label, "valid": False}

    est_dist = weights_to_dict(est_weights, industry_names)

    # 1. 31 行业对称 MAE（原始尺度）
    sym_mae_raw = mae_symmetric(true_dist_raw, est_dist, SW_INDUSTRIES)

    # 2. 31 行业对称 MAE（归一化）
    sym_mae_norm = mae_normalized(true_dist_norm, est_dist, SW_INDUSTRIES)

    # 3. 前十大/全量专用 MAE（原始）
    subset_mae_raw, missed, n_true, missed_w, over_w = mae_subset(true_dist_raw, est_dist)

    # 4. 前十大/全量专用 MAE（归一化）
    subset_mae_norm, _, _, _, _ = mae_subset(true_dist_norm, est_dist, normalize=True)

    # 5. Top-5 重叠
    overlap, overlap_inds = top_k_overlap(true_dist_raw, est_dist, k=5)

    return {
        "label": label,
        "valid": True,
        "sym_mae_raw": round(sym_mae_raw, 4),
        "sym_mae_norm": round(sym_mae_norm, 4),
        "subset_mae_raw": round(subset_mae_raw, 4),
        "subset_mae_norm": round(subset_mae_norm, 4),
        "missed": missed,
        "n_true": n_true,
        "missed_weight": round(missed_w, 4),
        "over_est_weight": round(over_w, 4),
        "top5_overlap": overlap,
        "top5_overlap_industries": overlap_inds,
        "true_sum": round(sum(true_dist_raw.values()), 4),
        "est_sum": round(sum(est_dist.values()), 4),
    }


def compare_methods(true_dist_raw: Dict[str, float],
                    true_dist_norm: Dict[str, float],
                    wls_weights: Optional[np.ndarray],
                    kf_weights: Optional[np.ndarray],
                    industry_names: List[str],
                    label: str = "") -> Dict:
    """同时验证 WLS 和 KF，返回对比结果。"""
    return {
        "label": label,
        "wls": validate_single_fund("", true_dist_raw, true_dist_norm,
                                     wls_weights, industry_names, f"WLS_{label}"),
        "kf": validate_single_fund("", true_dist_raw, true_dist_norm,
                                    kf_weights, industry_names, f"KF_{label}"),
    }
