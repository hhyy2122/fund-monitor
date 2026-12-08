"""
报告生成器：生成单基金调仓分析报告
"""
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from fund_monitor.analyzer import FundAnalysisResult

logger = logging.getLogger(__name__)


def generate_fund_report(result: FundAnalysisResult, out_path: str):
    """生成单基金 Markdown 分析报告"""
    lines = [
        f"# 基金调仓分析报告：{result.fund_name}",
        "",
        f"**基金代码**：{result.fund_code}",
        f"**分析时间**：{result.analysis_date}",
        f"**数据区间**：{result.date_range[0]} ~ {result.date_range[1]}（{result.total_days} 个交易日）",
        "",
        "---",
        "",
        "## 一、最新行业暴露",
        "",
        "### WLS 估计（Top 15）",
        "",
        "| 排名 | 行业 | 权重 |",
        "|------|------|------|",
    ]

    top_wls = sorted(result.latest_wls_weights.items(), key=lambda x: -x[1])[:15]
    for i, (ind, w) in enumerate(top_wls, 1):
        lines.append(f"| {i} | {ind} | {w:.2f}% |")

    lines.extend([
        "",
        "### KF 估计（Top 15）",
        "",
        "| 排名 | 行业 | 权重 |",
        "|------|------|------|",
    ])

    top_kf = sorted(result.latest_kf_weights.items(), key=lambda x: -x[1])[:15]
    for i, (ind, w) in enumerate(top_kf, 1):
        lines.append(f"| {i} | {ind} | {w:.2f}% |")

    # 近期调仓
    if result.recent_rebalance:
        lines.extend([
            "",
            "## 二、近期调仓（最近 20 个交易日）",
            "",
            "| 行业 | WLS 变化 | KF 变化 | 方向 |",
            "|------|---------|---------|------|",
        ])
        for r in result.recent_rebalance:
            lines.append(f"| {r['industry']} | {r['wls_change']:+.2f}% | {r['kf_change']:+.2f}% | {r['direction']} |")

    # 显著调仓预警
    lines.extend([
        "",
        "## 三、显著调仓预警",
        "",
    ])
    if result.significant_rebalance:
        lines.extend([
            "最近 5 个交易日出现显著调仓（|变化| ≥ 2%）：",
            "",
            "| 行业 | 变化 | 方向 | 当前权重 |",
            "|------|------|------|---------|",
        ])
        for r in result.significant_rebalance:
            lines.append(f"| {r['industry']} | {r['change']:+.2f}% | {r['direction']} | {r['current_weight']:.2f}% |")
    else:
        lines.append("最近 5 个交易日无显著调仓。")

    # 模拟组合净值跟踪
    if result.nav_tracking:
        nt = result.nav_tracking
        lines.extend([
            "",
            "## 四、模拟组合净值跟踪验证",
            "",
            "| 指标 | 数值 |",
            "|------|------|",
            f"| 相关性 | {nt.get('correlation', 'N/A')} |",
            f"| 跟踪误差（年化） | {nt.get('tracking_error_annual', 'N/A')}% |",
            f"| 基金区间收益 | {nt.get('fund_cum_return', 'N/A')}% |",
            f"| 模拟组合收益 | {nt.get('portfolio_cum_return', 'N/A')}% |",
            f"| Beta | {nt.get('beta', 'N/A')} |",
            f"| 交易日数 | {nt.get('n_days', 'N/A')} |",
        ])

    # 敏感性验证
    if result.sensitivity_validation:
        lines.extend([
            "",
            "## 五、调仓方向敏感性验证",
            "",
            "| 行业 | 推断变化 | 方向 | 调仓前相关性 | 调仓后相关性 | 相关性变化 | 验证结果 |",
            "|------|---------|------|-------------|-------------|-------------|---------|",
        ])
        for s in result.sensitivity_validation:
            lines.append(
                f"| {s['industry']} | {s['est_change']:+.2f}% | {s['direction']} | "
                f"{s['pre_correlation']} | {s['post_correlation']} | "
                f"{s['correlation_change']} | {s['sensitivity_validation']} |"
            )

    # 样本外验证
    if result.out_of_sample:
        oos = result.out_of_sample
        lines.extend([
            "",
            "## 六、样本外验证（报告期后 20 日）",
            "",
            "| 指标 | 数值 |",
            "|------|------|",
            f"| 相关性 | {oos.get('correlation', 'N/A')} |",
            f"| 跟踪误差（年化） | {oos.get('tracking_error_annual', 'N/A')}% |",
            f"| 交易日数 | {oos.get('n_days', 'N/A')} |",
        ])

    # 真实持仓对比
    if result.true_holdings:
        lines.extend([
            "",
            "## 七、真实持仓对比",
            "",
            "### 前十大重仓股",
            "",
            "| 排名 | 股票代码 | 股票名称 | 持仓比例 | 申万行业 |",
            "|------|---------|---------|---------|---------|",
        ])
        for i, h in enumerate(result.true_holdings.get("holdings", [])[:10], 1):
            lines.append(
                f"| {i} | {h['stock_code']} | {h['stock_name']} | "
                f"{h['ratio']:.2f}% | {h.get('industry', '未知')} |"
            )

        dist = result.true_holdings.get("distribution", {})
        lines.extend([
            "",
            "### 行业分布（前十大持仓）",
            "",
            "| 行业 | 权重 |",
            "|------|------|",
        ])
        for ind, w in sorted(dist.get("raw", {}).items(), key=lambda x: -x[1]):
            lines.append(f"| {ind} | {w:.2f}% |")

    lines.extend([
        "",
        "---",
        "",
        "*报告由基金调仓分析工具自动生成*",
    ])

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    logger.info(f"Report saved to {out_path}")


def generate_summary_table(results: List[FundAnalysisResult]) -> str:
    """生成多基金对比摘要表"""
    lines = [
        "# 多基金调仓分析对比",
        "",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        "| 基金 | 最新重仓行业 | 近期主要调仓 | 显著预警 | 跟踪相关性 |",
        "|------|-------------|-------------|---------|-----------|",
    ]

    for r in results:
        top_ind = max(r.latest_wls_weights.items(), key=lambda x: x[1])
        top_reb = r.recent_rebalance[0] if r.recent_rebalance else None
        alert_count = len(r.significant_rebalance)
        corr = r.nav_tracking.get("correlation", "N/A")

        lines.append(
            f"| {r.fund_name} | {top_ind[0]}({top_ind[1]:.1f}%) | "
            f"{top_reb['industry'] if top_reb else '无'}({top_reb['wls_change']:+.1f}%) | "
            f"{alert_count} 个 | {corr} |"
        )

    return "\n".join(lines)
