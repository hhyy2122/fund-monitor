"""
命令行工具：基金调仓分析

使用方式：
    fund-monitor --fund 005911
    fund-monitor --fund 005911 --name 广发双擎升级混合A
    fund-monitor --fund 005911 --quarters 2026-06-30 2026-09-30
    fund-monitor --fund 005911 --output report_005911.md
"""
import argparse
import json
import logging
import sys
from pathlib import Path

from fund_monitor.analyzer import FundAnalyzer, FundAnalysisResult
from fund_monitor.reporter import generate_fund_report, generate_summary_table
from fund_monitor.config import default_config

logging.basicConfig(
    level=getattr(logging, default_config.log_level),
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(
        description="主动基金高频调仓分析工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  fund-monitor --fund 005911
  fund-monitor --fund 005911 --quarters 2026-06-30 2026-09-30
  fund-monitor --fund 005911 --output analysis_005911.md
  fund-monitor --fund 005911 --json result_005911.json

环境变量：
  FUND_MONITOR_DATA_DIR     数据目录
  FUND_MONITOR_OUTPUT_DIR   输出目录
  FUND_MONITOR_LOG_LEVEL    日志级别（DEBUG/INFO/WARNING/ERROR）
        """
    )

    parser.add_argument("--fund", required=True,
                        help="基金代码，如 005911 或 005911.OF")
    parser.add_argument("--name", default=None,
                        help="基金名称（可选，默认使用内置映射）")
    parser.add_argument("--start-date", default="2023-01-01",
                        help="数据起始日期（默认 2023-01-01）")
    parser.add_argument("--window", type=int, default=60,
                        help="WLS 滚动窗口（默认 60 个交易日）")
    parser.add_argument("--half-life", type=float, default=30.0,
                        help="时间衰减半衰期（默认 30 个交易日）")
    parser.add_argument("--threshold", type=float, default=2.0,
                        help="显著调仓阈值（默认 2.0%%）")
    parser.add_argument("--quarters", nargs="+", default=None,
                        help="用于对比的报告期，如 2026-06-30 2026-09-30")
    parser.add_argument("--no-holdings", action="store_true",
                        help="不获取真实持仓（加快分析速度）")
    parser.add_argument("--output", "-o", default=None,
                        help="输出 Markdown 报告路径")
    parser.add_argument("--json", default=None,
                        help="输出 JSON 结果路径")
    parser.add_argument("--data-dir", default=None,
                        help="数据目录（可选）")

    args = parser.parse_args()

    # 创建分析器
    analyzer = FundAnalyzer(data_dir=args.data_dir)

    # 执行分析
    try:
        result = analyzer.analyze(
            fund_code=args.fund,
            fund_name=args.name,
            start_date=args.start_date,
            window=args.window,
            half_life=args.half_life,
            rebalance_threshold=args.threshold,
            fetch_holdings=not args.no_holdings,
            report_dates=args.quarters,
        )
    except Exception as e:
        logger.error(f"Analysis failed: {e}", exc_info=True)
        sys.exit(1)

    # 打印摘要
    print_summary(result)

    # 保存报告
    if args.output:
        generate_fund_report(result, args.output)
        logger.info(f"Report saved to {args.output}")

    # 保存 JSON
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(result.to_dict(), f, ensure_ascii=False, indent=2)
        logger.info(f"JSON result saved to {args.json}")


def print_summary(result: FundAnalysisResult):
    """打印分析摘要到控制台"""
    print("\n" + "=" * 70)
    print(f"基金调仓分析报告：{result.fund_name} ({result.fund_code})")
    print("=" * 70)
    print(f"分析时间：{result.analysis_date}")
    print(f"数据区间：{result.date_range[0]} ~ {result.date_range[1]} ({result.total_days} 个交易日)")

    # 最新行业暴露
    print("\n【最新行业暴露（WLS 估计）】")
    top_wls = sorted(result.latest_wls_weights.items(), key=lambda x: -x[1])[:10]
    for i, (ind, w) in enumerate(top_wls, 1):
        print(f"  {i:2d}. {ind:8s}: {w:6.2f}%")

    # 近期调仓
    if result.recent_rebalance:
        print("\n【近期调仓（最近 20 个交易日）】")
        for r in result.recent_rebalance[:8]:
            print(f"  {r['industry']:8s}: WLS {r['wls_change']:+6.2f}%  KF {r['kf_change']:+6.2f}%  {r['direction']}")

    # 显著调仓预警
    if result.significant_rebalance:
        print("\n【显著调仓预警（最近 5 日，|变化| ≥ 2%）】")
        for r in result.significant_rebalance:
            print(f"  ⚠ {r['industry']:8s}: {r['change']:+6.2f}%  {r['direction']}  当前权重 {r['current_weight']:.2f}%")
    else:
        print("\n【显著调仓预警】最近 5 日无显著调仓")

    # 验证指标
    if result.nav_tracking:
        print("\n【模拟组合净值跟踪】")
        nt = result.nav_tracking
        print(f"  相关性：{nt.get('correlation', 'N/A')}")
        print(f"  跟踪误差（年化）：{nt.get('tracking_error_annual', 'N/A')}%")
        print(f"  基金区间收益：{nt.get('fund_cum_return', 'N/A')}%")
        print(f"  模拟组合收益：{nt.get('portfolio_cum_return', 'N/A')}%")

    # 样本外验证
    if result.out_of_sample:
        print("\n【样本外验证（报告期后 20 日）】")
        oos = result.out_of_sample
        print(f"  相关性：{oos.get('correlation', 'N/A')}")
        print(f"  跟踪误差（年化）：{oos.get('tracking_error_annual', 'N/A')}%")

    # 敏感性验证
    if result.sensitivity_validation:
        print("\n【调仓方向敏感性验证（Top 5）】")
        for s in result.sensitivity_validation[:5]:
            print(f"  {s['industry']:8s}: {s['direction']} {s['est_change']:+6.2f}%  "
                  f"相关性 {s['pre_correlation']} → {s['post_correlation']}  {s['sensitivity_validation']}")

    # 真实持仓对比
    if result.true_holdings:
        print("\n【真实持仓行业分布（前十大）】")
        dist = result.true_holdings.get("distribution", {}).get("raw", {})
        for ind, w in sorted(dist.items(), key=lambda x: -x[1])[:5]:
            print(f"  {ind:8s}: {w:.2f}%")

    print("\n" + "=" * 70)


if __name__ == "__main__":
    main()
