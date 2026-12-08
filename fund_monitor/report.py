"""
报告生成模块
支持多报告期验证、调仓识别与行情验证。
"""
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, List

logger = logging.getLogger(__name__)

REPORT_DATES = ["2026-03-31", "2026-06-30", "2026-09-30"]
REPORT_LABELS = {
    "2026-03-31": "2026Q1",
    "2026-06-30": "2026Q2",
    "2026-09-30": "2026Q3",
}


def generate_markdown_report(results: Dict, holdings: Dict, out_path: str):
    """生成 Markdown 格式验证报告。"""
    lines = [
        "# 主动基金高频调仓监测 v3 - 验证报告",
        "",
        f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        "## 方法基准",
        "",
        "- **主基准**: 渤海证券《基于卡尔曼滤波的高频行业仓位测算研究》（2025-06-30）",
        "  - 大部分行业 MAE < 0.02，普通股票型 1.84%，偏股混合型 1.70%",
        "- **对比基准**: 方正金工《基金行业仓位测算优化》（2023-10-16）",
        "  - Lasso + 时间衰减 + 债券仓位限制，平均误差 0.51%",
        "",
        "## 数据质量检查",
        "",
        "| 基金 | 报告期 | 持仓数 | 权重和 | 未知行业权重 |",
        "|------|--------|--------|--------|--------------|",
    ]

    for code, h in holdings.items():
        for q_date in REPORT_DATES:
            q = h.get("quarters", {}).get(q_date, {})
            dist = q.get("distribution_full", {})
            if dist:
                lines.append(f"| {h['fund_name']} | {REPORT_LABELS[q_date]} | "
                             f"{dist['n_holdings']} | {dist['total_weight']:.2f}% | "
                             f"{dist['unknown_weight']:.2f}% |")

    # 多报告期 MAE 汇总
    for q_date in REPORT_DATES:
        lines.extend([
            "",
            f"## {REPORT_LABELS[q_date]} 前十大持仓验证（无前视偏差）",
            "",
            "| 基金 | WLS对称MAE | WLS前10MAE | KF对称MAE | KF前10MAE | WLS Top5重叠 | KF Top5重叠 |",
            "|------|-----------|-----------|----------|----------|-------------|------------|",
        ])

        for code, r in results.items():
            v = r.get("validations", {}).get(q_date, {})
            wls = v.get("wls", {})
            kf = v.get("kf", {})
            if wls.get("valid") and kf.get("valid"):
                lines.append(
                    f"| {r['fund_name']} | {wls['sym_mae_norm']:.2f}% | "
                    f"{wls['subset_mae_norm']:.2f}% | {kf['sym_mae_norm']:.2f}% | "
                    f"{kf['subset_mae_norm']:.2f}% | {wls['top5_overlap']}/5 | "
                    f"{kf['top5_overlap']}/5 |"
                )

        # 平均值
        wls_sym = [r["validations"][q_date]["wls"]["sym_mae_norm"] for r in results.values()
                   if r.get("validations", {}).get(q_date, {}).get("wls", {}).get("valid")]
        wls_sub = [r["validations"][q_date]["wls"]["subset_mae_norm"] for r in results.values()
                   if r.get("validations", {}).get(q_date, {}).get("wls", {}).get("valid")]
        kf_sym = [r["validations"][q_date]["kf"]["sym_mae_norm"] for r in results.values()
                  if r.get("validations", {}).get(q_date, {}).get("kf", {}).get("valid")]
        kf_sub = [r["validations"][q_date]["kf"]["subset_mae_norm"] for r in results.values()
                  if r.get("validations", {}).get(q_date, {}).get("kf", {}).get("valid")]

        if wls_sym:
            lines.extend([
                "",
                f"**{REPORT_LABELS[q_date]} 平均 MAE**:",
                f"- WLS 对称MAE(31行业,归一化): {sum(wls_sym)/len(wls_sym):.2f}%",
                f"- WLS 前10专用MAE(归一化): {sum(wls_sub)/len(wls_sub):.2f}%",
                f"- KF 对称MAE(31行业,归一化): {sum(kf_sym)/len(kf_sym):.2f}%",
                f"- KF 前10专用MAE(归一化): {sum(kf_sub)/len(kf_sub):.2f}%",
            ])

    # 调仓识别与科学验证
    for q1_date, q2_date in [("2026-03-31", "2026-06-30"),
                              ("2026-06-30", "2026-09-30")]:
        key = f"{q1_date}_to_{q2_date}"
        q1_label = REPORT_LABELS[q1_date]
        q2_label = REPORT_LABELS[q2_date]

        lines.extend([
            "",
            f"## 调仓识别：{q1_label} → {q2_label}",
            "",
            "### 模型推断的显著调仓",
            "",
            "| 基金 | 行业 | WLS推断变化 | WLS方向 | KF推断变化 | KF方向 |",
            "|------|------|-----------|---------|-----------|---------|",
        ])

        for code, r in results.items():
            rb = r.get("rebalance_analysis", {}).get(key, {})
            wls_rebs = rb.get("wls_est_rebalances", [])
            kf_rebs = rb.get("kf_est_rebalances", [])

            wls_map = {v["industry"]: v for v in wls_rebs}
            kf_map = {v["industry"]: v for v in kf_rebs}
            all_inds = set(wls_map.keys()) | set(kf_map.keys())

            for ind in sorted(all_inds, key=lambda x: -abs(wls_map.get(x, {}).get("change", 0))):
                w = wls_map.get(ind, {})
                k = kf_map.get(ind, {})
                lines.append(
                    f"| {r['fund_name']} | {ind} | "
                    f"{w.get('change', 0):+.2f}% | {w.get('direction', '-')} | "
                    f"{k.get('change', 0):+.2f}% | {k.get('direction', '-')} |"
                )

        # 模拟组合净值跟踪验证
        lines.extend([
            "",
            "### 模拟组合净值跟踪验证（报告期后）",
            "",
            "验证逻辑：用模型估计的行业权重构建模拟组合，检验其能否跟踪基金实际净值。",
            "相关性高、跟踪误差小，说明模型估计的行业暴露能解释基金净值波动。",
            "",
            "| 基金 | WLS相关性 | WLS跟踪误差(年化) | WLS基金收益 | WLS组合收益 | KF相关性 | KF跟踪误差(年化) | KF基金收益 | KF组合收益 |",
            "|------|----------|-----------------|------------|------------|----------|-----------------|------------|------------|",
        ])

        for code, r in results.items():
            rb = r.get("rebalance_analysis", {}).get(key, {})
            wls_nav = rb.get("wls_nav_tracking", {})
            kf_nav = rb.get("kf_nav_tracking", {})
            lines.append(
                f"| {r['fund_name']} | "
                f"{wls_nav.get('correlation', 'N/A')} | "
                f"{wls_nav.get('tracking_error_annual', 'N/A')}% | "
                f"{wls_nav.get('fund_cum_return', 'N/A')}% | "
                f"{wls_nav.get('portfolio_cum_return', 'N/A')}% | "
                f"{kf_nav.get('correlation', 'N/A')} | "
                f"{kf_nav.get('tracking_error_annual', 'N/A')}% | "
                f"{kf_nav.get('fund_cum_return', 'N/A')}% | "
                f"{kf_nav.get('portfolio_cum_return', 'N/A')}% |"
            )

        # 调仓方向的净值敏感性验证
        lines.extend([
            "",
            "### 调仓方向的净值敏感性验证",
            "",
            "验证逻辑：模型推断加仓某行业，则调仓后基金净值对该行业的敏感性（相关性）应上升；反之应下降。",
            "",
            "| 基金 | 行业 | WLS推断变化 | WLS调仓前相关性 | WLS调仓后相关性 | WLS相关性变化 | WLS验证 | KF推断变化 | KF相关性变化 | KF验证 |",
            "|------|------|-----------|--------------|--------------|-------------|---------|-----------|-------------|---------|",
        ])

        for code, r in results.items():
            rb = r.get("rebalance_analysis", {}).get(key, {})
            wls_sens = rb.get("wls_sensitivity", [])
            kf_sens = rb.get("kf_sensitivity", [])

            wls_map = {v["industry"]: v for v in wls_sens}
            kf_map = {v["industry"]: v for v in kf_sens}
            all_inds = set(wls_map.keys()) | set(kf_map.keys())

            for ind in sorted(all_inds, key=lambda x: -abs(wls_map.get(x, {}).get("est_change", 0)))[:5]:
                w = wls_map.get(ind, {})
                k = kf_map.get(ind, {})
                lines.append(
                    f"| {r['fund_name']} | {ind} | "
                    f"{w.get('est_change', 0):+.2f}% | "
                    f"{w.get('pre_correlation', 'N/A')} | "
                    f"{w.get('post_correlation', 'N/A')} | "
                    f"{w.get('correlation_change', 'N/A')} | "
                    f"{w.get('sensitivity_validation', '-')} | "
                    f"{k.get('est_change', 0):+.2f}% | "
                    f"{k.get('correlation_change', 'N/A')} | "
                    f"{k.get('sensitivity_validation', '-')} |"
                )

        # 样本外验证
        lines.extend([
            "",
            "### 样本外验证（报告期后 20 日）",
            "",
            "验证逻辑：用报告期后的数据检验模型估计权重的持续性。",
            "",
            "| 基金 | WLS样本外相关性 | WLS样本外跟踪误差 | KF样本外相关性 | KF样本外跟踪误差 |",
            "|------|---------------|-----------------|---------------|-----------------|",
        ])

        for code, r in results.items():
            rb = r.get("rebalance_analysis", {}).get(key, {})
            wls_oos = rb.get("wls_oos", {})
            kf_oos = rb.get("kf_oos", {})
            lines.append(
                f"| {r['fund_name']} | "
                f"{wls_oos.get('correlation', 'N/A')} | "
                f"{wls_oos.get('tracking_error_annual', 'N/A')}% | "
                f"{kf_oos.get('correlation', 'N/A')} | "
                f"{kf_oos.get('tracking_error_annual', 'N/A')}% |"
            )

        # 与真实披露调仓的一致性评估
        lines.extend([
            "",
            "### 模型推断与真实披露调仓的一致性",
            "",
            "| 基金 | WLS方向准确率 | WLS召回率 | WLS精确率 | KF方向准确率 | KF召回率 | KF精确率 |",
            "|------|-------------|----------|----------|-------------|----------|----------|",
        ])

        for code, r in results.items():
            rb = r.get("rebalance_analysis", {}).get(key, {})
            wls_eval = rb.get("wls_consistency", {})
            kf_eval = rb.get("kf_consistency", {})
            lines.append(
                f"| {r['fund_name']} | "
                f"{wls_eval.get('direction_accuracy', 'N/A')} | "
                f"{wls_eval.get('recall', 'N/A')} | "
                f"{wls_eval.get('precision', 'N/A')} | "
                f"{kf_eval.get('direction_accuracy', 'N/A')} | "
                f"{kf_eval.get('recall', 'N/A')} | "
                f"{kf_eval.get('precision', 'N/A')} |"
            )

    # 与基准对比
    lines.extend([
        "",
        "## 与基准对比",
        "",
        "| 指标 | 本项目 WLS | 本项目 KF | 渤海证券基准 | 方正金工基准 |",
        "|------|-----------|----------|-------------|-------------|",
    ])

    for q_date in REPORT_DATES:
        wls_sym = [r["validations"][q_date]["wls"]["sym_mae_norm"] for r in results.values()
                   if r.get("validations", {}).get(q_date, {}).get("wls", {}).get("valid")]
        kf_sym = [r["validations"][q_date]["kf"]["sym_mae_norm"] for r in results.values()
                  if r.get("validations", {}).get(q_date, {}).get("kf", {}).get("valid")]
        if wls_sym:
            lines.append(
                f"| {REPORT_LABELS[q_date]} 31行业对称MAE | "
                f"{sum(wls_sym)/len(wls_sym):.2f}% | {sum(kf_sym)/len(kf_sym):.2f}% | "
                f"~1.6-1.8% | - |"
            )

    lines.extend([
        "",
        "**说明**：",
        "- 渤海证券基准为全样本（1101只基金）平均，覆盖全量持仓，与本文前十大验证口径不同",
        "- 方正金工基准为行业组合+Lasso，使用基金自身持仓构建行业组合，与本文使用公共行业指数不同",
        "- 本项目 MAE 高于基准，主要原因：样本量较小、使用公共行业指数、未纳入风格因子、前十大持仓验证口径更严格",
        "",
        "## 局限与说明",
        "",
        "1. 本验证使用报告期当日或之前的估计值，严格避免前视偏差。",
        "2. 前十大持仓通常仅占基金总仓位的 40-70%，剩余仓位无法验证。",
        "3. 申万一级行业共 31 个，对细分行业（如白酒 vs 食品）区分不足。",
        "4. 模型未纳入风格因子（大盘/小盘、成长/价值），可能影响估计精度。",
        "5. 港股行业映射依赖硬编码回退表，可能存在误差。",
        "6. 调仓识别阈值设为 3%，可能遗漏小幅但重要的调仓。",
        "",
        "---",
        "",
        "*数据来源: 同花顺iFind、AKShare、申万行业指数*",
    ])

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    logger.info(f"Report saved to {out_path}")


def save_results_json(results: Dict, out_path: str):
    """保存结构化结果。"""
    def convert(obj):
        if hasattr(obj, "tolist"):
            return obj.tolist()
        if isinstance(obj, dict):
            return {k: convert(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [convert(v) for v in obj]
        return obj

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(convert(results), f, ensure_ascii=False, indent=2)
    logger.info(f"Results saved to {out_path}")
