# Fund Monitor - 主动基金高频调仓监测工具

基于 WLS（加权最小二乘）和卡尔曼滤波的基金行业仓位估计与调仓分析工具。

## 功能特性

- **行业仓位估计**：基于基金净值和申万行业指数，估计基金当前行业暴露
- **调仓识别**：识别近期行业权重变化，发现显著调仓行为
- **科学验证**：模拟组合净值跟踪、调仓方向敏感性验证、样本外验证
- **数据缓存**：本地 Parquet 缓存，支持增量更新，避免重复下载
- **命令行工具**：简单易用的 CLI 接口
- **可迁移**：标准 Python 包，支持 pip 安装

## 方法基准

- **主基准**：渤海证券《基于卡尔曼滤波的高频行业仓位测算研究》（2025-06-30）
  - 大部分行业 MAE < 0.02，普通股票型 1.84%，偏股混合型 1.70%
- **对比基准**：方正金工《基金行业仓位测算优化》（2023-10-16）
  - Lasso + 时间衰减 + 债券仓位限制，平均误差 0.51%

## 安装

### 从源码安装

```bash
# 克隆或下载源码
cd fund-monitor

# 安装依赖
pip install -r requirements.txt

# 安装包
pip install -e .

# 或安装开发依赖
pip install -e ".[dev]"
```

### 从 wheel 安装

```bash
pip install fund_monitor-3.0.0-py3-none-any.whl
```

## 快速开始

### 命令行使用

```bash
# 基本分析
fund-monitor --fund 005911

# 指定报告期对比
fund-monitor --fund 005911 --quarters 2026-06-30 2026-09-30

# 生成报告
fund-monitor --fund 005911 \
    --quarters 2026-06-30 2026-09-30 \
    --output analysis_005911.md \
    --json result_005911.json

# 快速分析（不获取真实持仓）
fund-monitor --fund 005911 --no-holdings
```

### Python API 使用

```python
from fund_monitor import FundAnalyzer

# 创建分析器
analyzer = FundAnalyzer()

# 分析基金
result = analyzer.analyze(
    fund_code="005911",
    report_dates=["2026-06-30", "2026-09-30"]
)

# 查看结果
print(f"基金：{result.fund_name}")
print(f"最新行业暴露：{result.latest_wls_weights}")
print(f"近期调仓：{result.recent_rebalance}")
print(f"显著调仓预警：{result.significant_rebalance}")
print(f"跟踪相关性：{result.nav_tracking['correlation']}")
```

## 命令行参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--fund` | 基金代码（必填） | - |
| `--name` | 基金名称 | 内置映射 |
| `--start-date` | 数据起始日期 | 2023-01-01 |
| `--window` | WLS 滚动窗口 | 60 |
| `--half-life` | 时间衰减半衰期 | 30.0 |
| `--threshold` | 显著调仓阈值（%） | 2.0 |
| `--quarters` | 对比报告期 | None |
| `--no-holdings` | 不获取真实持仓 | False |
| `--output` | Markdown 报告路径 | None |
| `--json` | JSON 结果路径 | None |

## 环境变量

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `FUND_MONITOR_DATA_DIR` | 数据目录 | `~/.fund_monitor/data` |
| `FUND_MONITOR_OUTPUT_DIR` | 输出目录 | `~/.fund_monitor/output` |
| `FUND_MONITOR_LOG_LEVEL` | 日志级别 | INFO |
| `FUND_MONITOR_CACHE_AGE` | 缓存有效期（小时） | 24 |

## 输出内容

- **最新行业暴露**：WLS/KF 估计的行业权重 Top 15
- **近期调仓**：最近 20 个交易日的行业权重变化
- **显著调仓预警**：最近 5 日 |变化| ≥ 2% 的行业
- **模拟组合净值跟踪**：相关性、跟踪误差、累计收益对比
- **调仓方向敏感性验证**：调仓前后基金净值与行业指数相关性变化
- **样本外验证**：报告期后 20 日的跟踪效果
- **真实持仓对比**：iFind 获取的前十大重仓股及行业分布

## 数据存储

工具使用本地 Parquet 文件缓存数据：

- **行业指数**：`~/.fund_monitor/data/sw_index_returns.parquet`
- **基金净值**：`~/.fund_monitor/data/fund_nav_{code}.parquet`

缓存有效期 24 小时，支持增量更新。

## 项目结构

```
fund-monitor/
├── pyproject.toml          # 打包配置
├── setup.py               # 兼容安装
├── requirements.txt       # 依赖列表
├── README.md              # 项目说明
├── fund_monitor/          # 主包
│   ├── __init__.py        # 包初始化
│   ├── __main__.py        # python -m 入口
│   ├── cli.py             # 命令行接口
│   ├── analyzer.py        # 核心分析器
│   ├── models.py          # WLS + 卡尔曼滤波
│   ├── data_loader.py     # 数据加载
│   ├── holdings.py        # 持仓获取
│   ├── validation.py      # 验证模块
│   ├── rebalance.py       # 调仓识别
│   ├── reporter.py        # 报告生成
│   ├── storage.py         # 数据缓存
│   └── config.py          # 配置管理
├── tests/                 # 单元测试
├── docs/                  # 文档
└── examples/              # 示例代码
```

## 开发

```bash
# 安装开发依赖
pip install -e ".[dev]"

# 运行测试
pytest tests/ -v

# 代码格式化
black fund_monitor/

# 代码检查
flake8 fund_monitor/
```

## 许可证

MIT License

## 免责声明

本工具仅供研究参考，不构成投资建议。基金调仓估计存在误差，实际投资请以基金公司披露信息为准。
