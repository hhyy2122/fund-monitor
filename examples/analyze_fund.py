#!/usr/bin/env python3
"""
示例：分析单只基金的调仓行为
"""
from fund_monitor import FundAnalyzer


def main():
    # 创建分析器
    analyzer = FundAnalyzer()

    # 分析基金
    print("正在分析广发双擎升级混合A...")
    result = analyzer.analyze(
        fund_code="005911",
        report_dates=["2026-06-30", "2026-09-30"]
    )

    # 打印摘要
    print(f"\n基金：{result.fund_name} ({result.fund_code})")
    print(f"数据区间：{result.date_range[0]} ~ {result.date_range[1]}")

    print("\n最新行业暴露（Top 5）：")
    top5 = sorted(result.latest_wls_weights.items(), key=lambda x: -x[1])[:5]
    for ind, w in top5:
        print(f"  {ind}: {w:.2f}%")

    print("\n近期主要调仓：")
    for r in result.recent_rebalance[:3]:
        print(f"  {r['industry']}: {r['wls_change']:+.2f}% ({r['direction']})")

    print("\n显著调仓预警：")
    for r in result.significant_rebalance:
        print(f"  ⚠ {r['industry']}: {r['change']:+.2f}% ({r['direction']})")

    print(f"\n模拟组合跟踪相关性：{result.nav_tracking.get('correlation', 'N/A')}")
    print(f"样本外跟踪相关性：{result.out_of_sample.get('correlation', 'N/A')}")


if __name__ == "__main__":
    main()
