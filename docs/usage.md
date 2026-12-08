# 使用指南

## 安装指南

### 系统要求

- Python 3.9 或更高版本
- 支持 Windows、macOS、Linux

### 安装步骤

1. **安装 Python 依赖**

```bash
pip install -r requirements.txt
```

2. **安装工具包**

```bash
# 开发模式安装（推荐）
pip install -e .

# 或构建 wheel 后安装
python -m build
pip install dist/fund_monitor-3.0.0-py3-none-any.whl
```

3. **验证安装**

```bash
fund-monitor --help
```

## 基本使用

### 分析单只基金

```bash
fund-monitor --fund 005911
```

输出示例：
```
======================================================================
基金调仓分析报告：广发双擎升级混合A (005911.OF)
======================================================================
分析时间：2026-12-08 22:38
数据区间：2023-01-04 ~ 2026-11-27 (938 个交易日)

【最新行业暴露（WLS 估计）】
   1. 电子      :  39.73%
   2. 食品饮料    :  26.43%
   3. 银行      :  12.87%
   ...

【近期调仓（最近 20 个交易日）】
  通信      : WLS -31.92%  KF  -7.04%  减仓
  食品饮料    : WLS +26.43%  KF  +2.58%  加仓
  ...

【显著调仓预警（最近 5 日，|变化| ≥ 2%）】
  ⚠ 国防军工    :  -6.02%  减仓  当前权重 0.58%
  ⚠ 银行      :  +5.27%  加仓  当前权重 12.87%
```

### 生成详细报告

```bash
fund-monitor --fund 005911 \
    --quarters 2026-06-30 2026-09-30 \
    --output report_005911.md \
    --json result_005911.json
```

### 批量分析

```python
from fund_monitor import FundAnalyzer

funds = ["005911", "003095", "320007"]
analyzer = FundAnalyzer()

for code in funds:
    result = analyzer.analyze(code)
    print(f"{result.fund_name}: {result.latest_wls_weights}")
```

## 高级用法

### 自定义模型参数

```bash
fund-monitor --fund 005911 \
    --window 90 \
    --half-life 45 \
    --threshold 3.0
```

### 使用环境变量配置

```bash
export FUND_MONITOR_DATA_DIR=/path/to/data
export FUND_MONITOR_OUTPUT_DIR=/path/to/output
export FUND_MONITOR_LOG_LEVEL=DEBUG

fund-monitor --fund 005911
```

### 编程接口

```python
from fund_monitor import FundAnalyzer, IndexDataStore

# 自定义数据目录
analyzer = FundAnalyzer(data_dir="/custom/data/dir")

# 分析基金
result = analyzer.analyze(
    fund_code="005911",
    start_date="2024-01-01",
    window=90,
    half_life=45.0,
    rebalance_threshold=3.0,
    fetch_holdings=True,
    report_dates=["2026-06-30", "2026-09-30"]
)

# 访问详细结果
print(result.latest_wls_weights)      # WLS 最新权重
print(result.latest_kf_weights)       # KF 最新权重
print(result.recent_rebalance)        # 近期调仓
print(result.significant_rebalance)   # 显著调仓
print(result.nav_tracking)            # 净值跟踪
print(result.sensitivity_validation)  # 敏感性验证
print(result.out_of_sample)           # 样本外验证
print(result.true_holdings)           # 真实持仓

# 管理缓存
store = IndexDataStore()
print(store.get_info())               # 缓存信息
store.update_incremental()            # 增量更新
```

## 数据说明

### 数据来源

- **基金净值**：通过 AKShare 获取（天天基金网）
- **行业指数**：申万一级行业指数，通过 AKShare 获取
- **真实持仓**：通过同花顺 iFind MCP 获取

### 数据缓存

工具自动缓存数据到本地：

- 行业指数：`~/.fund_monitor/data/sw_index_returns.parquet`
- 基金净值：`~/.fund_monitor/data/fund_nav_{code}.parquet`

缓存有效期 24 小时，支持增量更新。

### 数据更新

```python
from fund_monitor import IndexDataStore

store = IndexDataStore()

# 检查缓存状态
info = store.get_info()
print(f"缓存日期范围：{info['date_range']}")
print(f"缓存是否有效：{info['is_valid']}")

# 增量更新
store.update_incremental()

# 强制刷新
store.get_data(force_refresh=True)
```

## 验证指标说明

### 1. 模拟组合净值跟踪

- **相关性**：模拟组合与基金净值日收益的相关系数（越高越好）
- **跟踪误差**：两者差异的年化标准差（越低越好）
- **累计收益对比**：模拟组合与基金净值的区间收益

### 2. 调仓方向敏感性验证

- **验证通过**：模型推断加仓后，基金净值对该行业敏感性上升
- **验证失败**：模型推断加仓后，基金净值对该行业敏感性下降
- **中性**：敏感性变化不明显

### 3. 样本外验证

用报告期后 20 个交易日的数据检验模型估计的持续性。

## 常见问题

### Q: 分析结果不准确怎么办？

A: 可以尝试：
1. 调整 `--window` 和 `--half-life` 参数
2. 增加数据历史长度（`--start-date` 提前）
3. 检查基金是否发生大额申购赎回

### Q: 如何加快分析速度？

A: 
1. 使用 `--no-holdings` 跳过真实持仓获取
2. 确保数据缓存有效（24 小时内）
3. 批量分析时复用分析器实例

### Q: 支持哪些基金？

A: 支持所有 AKShare 可获取净值的开放式基金，包括：
- 普通股票型基金
- 偏股混合型基金
- 灵活配置型基金

### Q: 数据更新频率？

A: 
- 基金净值：每日更新
- 行业指数：每日更新
- 真实持仓：季报披露后更新

## 技术支持

- 项目地址：https://github.com/your-org/fund-monitor
- 问题反馈：https://github.com/your-org/fund-monitor/issues
- 文档：https://fund-monitor.readthedocs.io
