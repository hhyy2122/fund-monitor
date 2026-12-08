"""
调仓识别与科学验证模块

正确的验证逻辑：
模型推断的行业暴露，应该能够解释基金净值的实际波动。

核心方法：
1. 模拟组合净值跟踪：用估计权重构建行业组合，检验其能否跟踪基金净值
2. 调仓方向的净值敏感性：模型推断加仓后，基金净值对该行业的敏感性是否上升
3. 暴露持续性：报告期后的模拟组合是否仍然有效
"""
import logging
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def build_simulated_portfolio(weights: Dict[str, float],
                              index_returns: pd.DataFrame,
                              index_meta: Dict[str, str]) -> pd.Series:
    """
    用估计的行业权重构建模拟组合日收益序列。
    """
    name_to_code = {v: k for k, v in index_meta.items()}

    portfolio_return = pd.Series(0.0, index=index_returns.index)
    total_weight = 0.0

    for ind, w in weights.items():
        if ind == "未知" or w <= 0:
            continue
        code = name_to_code.get(ind)
        if code is None or code not in index_returns.columns:
            continue
        # 权重从百分比转为小数
        portfolio_return += index_returns[code] * (w / 100.0)
        total_weight += w / 100.0

    # 如果总权重小于 1，剩余部分视为现金（收益为 0）
    # 如果总权重大于 1，归一化
    if total_weight > 1.0:
        portfolio_return = portfolio_return / total_weight

    return portfolio_return


def evaluate_nav_tracking(est_weights: Dict[str, float],
                          fund_returns: pd.Series,
                          index_returns: pd.DataFrame,
                          index_meta: Dict[str, str],
                          start_date: Optional[str] = None,
                          end_date: Optional[str] = None) -> Dict:
    """
    评估模拟组合对基金净值的跟踪能力。

    指标：
    - 相关性：模拟组合与基金净值日收益的相关性
    - 跟踪误差：两者差异的标准差（年化）
    - 信息比率：跟踪误差的倒数（相对表现）
    - Beta：基金净值对模拟组合的回归系数
    """
    portfolio = build_simulated_portfolio(est_weights, index_returns, index_meta)

    if start_date:
        portfolio = portfolio[portfolio.index >= start_date]
        fund_returns = fund_returns[fund_returns.index >= start_date]
    if end_date:
        portfolio = portfolio[portfolio.index <= end_date]
        fund_returns = fund_returns[fund_returns.index <= end_date]

    common = portfolio.index.intersection(fund_returns.index)
    portfolio = portfolio.loc[common]
    fund_returns = fund_returns.loc[common]

    if len(common) < 20:
        return {"correlation": None, "tracking_error": None, "beta": None, "n_days": len(common)}

    # 相关性
    correlation = portfolio.corr(fund_returns)

    # 跟踪误差（日频标准差，年化）
    diff = fund_returns - portfolio
    tracking_error_daily = diff.std()
    tracking_error_annual = tracking_error_daily * np.sqrt(252)

    # Beta：基金收益对模拟组合收益的回归系数
    if portfolio.std() > 1e-10:
        beta = portfolio.cov(fund_returns) / portfolio.var()
    else:
        beta = None

    # 累计收益对比
    fund_cum = (1 + fund_returns).prod() - 1
    portfolio_cum = (1 + portfolio).prod() - 1

    return {
        "correlation": round(correlation, 4) if not np.isnan(correlation) else None,
        "tracking_error_annual": round(tracking_error_annual * 100, 2) if not np.isnan(tracking_error_annual) else None,
        "beta": round(beta, 4) if beta is not None and not np.isnan(beta) else None,
        "fund_cum_return": round(fund_cum * 100, 2),
        "portfolio_cum_return": round(portfolio_cum * 100, 2),
        "n_days": len(common),
    }


def evaluate_sensitivity_change(est_q1: Dict[str, float],
                                est_q2: Dict[str, float],
                                fund_returns: pd.Series,
                                index_returns: pd.DataFrame,
                                index_meta: Dict[str, str],
                                q1_date: str,
                                q2_date: str,
                                window: int = 20) -> Dict:
    """
    评估模型推断的调仓方向是否被净值敏感性变化所验证。

    逻辑：
    - 模型推断加仓某行业，则调仓后基金净值对该行业的敏感性（相关性）应上升
    - 模型推断减仓某行业，则调仓后基金净值对该行业的敏感性应下降

    方法：
    - 计算调仓前（Q1前window日）和调仓后（Q2后window日）基金净值与行业指数的相关性
    - 比较相关性变化方向与模型推断的调仓方向是否一致
    """
    name_to_code = {v: k for k, v in index_meta.items()}

    # 确定调仓前后窗口
    q1_idx = index_returns.index.searchsorted(pd.Timestamp(q1_date))
    q2_idx = index_returns.index.searchsorted(pd.Timestamp(q2_date))

    pre_start = max(0, q1_idx - window)
    pre_end = q1_idx
    post_start = q2_idx
    post_end = min(len(index_returns), q2_idx + window)

    pre_fund = fund_returns.iloc[pre_start:pre_end]
    post_fund = fund_returns.iloc[post_start:post_end]
    pre_index = index_returns.iloc[pre_start:pre_end]
    post_index = index_returns.iloc[post_start:post_end]

    results = []
    for ind in set(est_q1.keys()) | set(est_q2.keys()):
        if ind == "未知":
            continue
        code = name_to_code.get(ind)
        if code is None:
            continue

        est_change = est_q2.get(ind, 0.0) - est_q1.get(ind, 0.0)
        if abs(est_change) < 2.0:  # 只关注显著调仓
            continue

        # 计算调仓前后相关性
        pre_corr = pre_fund.corr(pre_index[code]) if len(pre_fund) > 5 else None
        post_corr = post_fund.corr(post_index[code]) if len(post_fund) > 5 else None

        if pre_corr is None or post_corr is None or np.isnan(pre_corr) or np.isnan(post_corr):
            sensitivity_validation = "数据不足"
        else:
            corr_change = post_corr - pre_corr
            # 模型加仓，相关性应上升；模型减仓，相关性应下降
            if est_change > 0 and corr_change > 0.05:
                sensitivity_validation = "验证通过"
            elif est_change < 0 and corr_change < -0.05:
                sensitivity_validation = "验证通过"
            elif abs(corr_change) <= 0.05:
                sensitivity_validation = "中性"
            else:
                sensitivity_validation = "验证失败"

        results.append({
            "industry": ind,
            "est_change": round(est_change, 2),
            "direction": "加仓" if est_change > 0 else "减仓",
            "pre_correlation": round(pre_corr, 4) if pre_corr is not None and not np.isnan(pre_corr) else None,
            "post_correlation": round(post_corr, 4) if post_corr is not None and not np.isnan(post_corr) else None,
            "correlation_change": round(post_corr - pre_corr, 4) if pre_corr is not None and post_corr is not None and not np.isnan(pre_corr) and not np.isnan(post_corr) else None,
            "sensitivity_validation": sensitivity_validation,
        })

    results.sort(key=lambda x: -abs(x["est_change"]))
    return results


def evaluate_out_of_sample(est_weights: Dict[str, float],
                           fund_returns: pd.Series,
                           index_returns: pd.DataFrame,
                           index_meta: Dict[str, str],
                           report_date: str,
                           forward_days: int = 20) -> Dict:
    """
    样本外验证：用报告期后的数据检验估计权重的持续性。
    """
    report_idx = index_returns.index.searchsorted(pd.Timestamp(report_date))
    forward_end = min(len(index_returns), report_idx + forward_days)

    future_index = index_returns.iloc[report_idx:forward_end]
    future_fund = fund_returns.iloc[report_idx:forward_end]

    if len(future_fund) < 5:
        return {"correlation": None, "tracking_error": None, "n_days": len(future_fund)}

    portfolio = build_simulated_portfolio(est_weights, future_index, index_meta)
    common = portfolio.index.intersection(future_fund.index)
    portfolio = portfolio.loc[common]
    future_fund = future_fund.loc[common]

    correlation = portfolio.corr(future_fund)
    tracking_error = (future_fund - portfolio).std() * np.sqrt(252)

    return {
        "correlation": round(correlation, 4) if not np.isnan(correlation) else None,
        "tracking_error_annual": round(tracking_error * 100, 2) if not np.isnan(tracking_error) else None,
        "n_days": len(common),
    }


def compare_rebalance_methods(true_q1: Dict[str, float],
                              true_q2: Dict[str, float],
                              wls_q1: Optional[Dict[str, float]],
                              wls_q2: Optional[Dict[str, float]],
                              kf_q1: Optional[Dict[str, float]],
                              kf_q2: Optional[Dict[str, float]],
                              fund_returns: pd.Series,
                              index_returns: pd.DataFrame,
                              index_meta: Dict[str, str],
                              q1_date: str,
                              q2_date: str) -> Dict:
    """
    完整对比 WLS 和 KF 的调仓识别与科学验证。
    """
    # 1. 识别真实显著调仓（用于一致性评估）
    from fund_monitor.rebalance import identify_estimated_rebalance as identify_true
    true_rebalances = identify_true(true_q1, true_q2, threshold=3.0)

    # 2. 识别模型估计的显著调仓
    wls_est_rebalances = identify_estimated_rebalance(wls_q1, wls_q2, threshold=2.0) if wls_q1 and wls_q2 else []
    kf_est_rebalances = identify_estimated_rebalance(kf_q1, kf_q2, threshold=2.0) if kf_q1 and kf_q2 else []

    # 3. 模拟组合净值跟踪（Q2 报告期后）
    wls_nav_tracking = evaluate_nav_tracking(wls_q2, fund_returns, index_returns, index_meta,
                                              start_date=q2_date) if wls_q2 else {}
    kf_nav_tracking = evaluate_nav_tracking(kf_q2, fund_returns, index_returns, index_meta,
                                             start_date=q2_date) if kf_q2 else {}

    # 4. 调仓方向的净值敏感性验证
    wls_sensitivity = evaluate_sensitivity_change(wls_q1, wls_q2, fund_returns, index_returns,
                                                   index_meta, q1_date, q2_date) if wls_q1 and wls_q2 else []
    kf_sensitivity = evaluate_sensitivity_change(kf_q1, kf_q2, fund_returns, index_returns,
                                                  index_meta, q1_date, q2_date) if kf_q1 and kf_q2 else []

    # 5. 样本外验证（Q2 报告期后 20 日）
    wls_oos = evaluate_out_of_sample(wls_q2, fund_returns, index_returns, index_meta,
                                      q2_date) if wls_q2 else {}
    kf_oos = evaluate_out_of_sample(kf_q2, fund_returns, index_returns, index_meta,
                                     q2_date) if kf_q2 else {}

    # 6. 与真实披露调仓的一致性评估
    wls_consistency = evaluate_estimated_rebalance_with_truth(wls_est_rebalances, true_rebalances)
    kf_consistency = evaluate_estimated_rebalance_with_truth(kf_est_rebalances, true_rebalances)

    return {
        "true_rebalances": true_rebalances,
        "wls_est_rebalances": wls_est_rebalances,
        "kf_est_rebalances": kf_est_rebalances,
        "wls_nav_tracking": wls_nav_tracking,
        "kf_nav_tracking": kf_nav_tracking,
        "wls_sensitivity": wls_sensitivity,
        "kf_sensitivity": kf_sensitivity,
        "wls_oos": wls_oos,
        "kf_oos": kf_oos,
        "wls_consistency": wls_consistency,
        "kf_consistency": kf_consistency,
    }


def identify_estimated_rebalance(est_q1: Dict[str, float],
                                 est_q2: Dict[str, float],
                                 threshold: float = 2.0) -> List[Dict]:
    """识别模型估计的显著调仓。"""
    industries = set(est_q1.keys()) | set(est_q2.keys())
    industries.discard("未知")

    rebalances = []
    for ind in industries:
        w1 = est_q1.get(ind, 0.0)
        w2 = est_q2.get(ind, 0.0)
        change = w2 - w1

        if abs(change) >= threshold:
            rebalances.append({
                "industry": ind,
                "q1_weight": round(w1, 2),
                "q2_weight": round(w2, 2),
                "change": round(change, 2),
                "direction": "加仓" if change > 0 else "减仓",
            })

    rebalances.sort(key=lambda x: -abs(x["change"]))
    return rebalances


def evaluate_estimated_rebalance_with_truth(est_rebalances: List[Dict],
                                            true_rebalances: List[Dict]) -> Dict:
    """评估模型推断的调仓与真实披露调仓的一致性。"""
    true_map = {r["industry"]: r for r in true_rebalances}
    est_map = {r["industry"]: r for r in est_rebalances}

    all_inds = set(true_map.keys()) | set(est_map.keys())

    correct_direction = 0
    total_direction = 0
    true_positive = 0
    false_positive = 0
    false_negative = 0
    details = []

    for ind in all_inds:
        true_chg = true_map.get(ind, {}).get("change", 0.0)
        est_chg = est_map.get(ind, {}).get("change", 0.0)

        if abs(true_chg) >= 3.0:
            total_direction += 1
            is_correct = (true_chg > 0 and est_chg > 0) or (true_chg < 0 and est_chg < 0)
            if is_correct:
                correct_direction += 1

        true_significant = abs(true_chg) >= 3.0
        est_significant = abs(est_chg) >= 2.0

        if true_significant and est_significant:
            true_positive += 1
        elif not true_significant and est_significant:
            false_positive += 1
        elif true_significant and not est_significant:
            false_negative += 1

        if true_significant or est_significant:
            details.append({
                "industry": ind,
                "true_change": round(true_chg, 2),
                "est_change": round(est_chg, 2),
                "true_significant": true_significant,
                "est_significant": est_significant,
                "direction_correct": (true_chg > 0 and est_chg > 0) or (true_chg < 0 and est_chg < 0),
            })

    direction_accuracy = correct_direction / total_direction if total_direction > 0 else None
    recall = true_positive / (true_positive + false_negative) if (true_positive + false_negative) > 0 else None
    precision = true_positive / (true_positive + false_positive) if (true_positive + false_positive) > 0 else None

    return {
        "direction_accuracy": round(direction_accuracy, 4) if direction_accuracy is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "precision": round(precision, 4) if precision is not None else None,
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "details": sorted(details, key=lambda x: -abs(x["true_change"])),
    }
