"""
配置管理模块
支持配置文件和环境变量。
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class FundMonitorConfig:
    """工具配置"""

    # 数据配置
    data_dir: str = field(default_factory=lambda: str(Path.home() / ".fund_monitor" / "data"))
    cache_max_age_hours: int = 24

    # 模型配置
    default_window: int = 60
    default_half_life: float = 30.0
    default_stock_cap: float = 0.95
    default_rebalance_threshold: float = 2.0

    # 数据源配置
    akshare_timeout: int = 30
    ifind_enabled: bool = True

    # 输出配置
    default_output_dir: str = field(default_factory=lambda: str(Path.home() / ".fund_monitor" / "output"))

    # 日志配置
    log_level: str = "INFO"

    @classmethod
    def from_file(cls, path: str) -> "FundMonitorConfig":
        """从 JSON 文件加载配置"""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return cls(**data)

    @classmethod
    def from_env(cls) -> "FundMonitorConfig":
        """从环境变量加载配置"""
        config = cls()

        if os.getenv("FUND_MONITOR_DATA_DIR"):
            config.data_dir = os.getenv("FUND_MONITOR_DATA_DIR")
        if os.getenv("FUND_MONITOR_OUTPUT_DIR"):
            config.default_output_dir = os.getenv("FUND_MONITOR_OUTPUT_DIR")
        if os.getenv("FUND_MONITOR_LOG_LEVEL"):
            config.log_level = os.getenv("FUND_MONITOR_LOG_LEVEL")
        if os.getenv("FUND_MONITOR_CACHE_AGE"):
            config.cache_max_age_hours = int(os.getenv("FUND_MONITOR_CACHE_AGE"))

        return config

    def save(self, path: str):
        """保存配置到文件"""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        data = {
            "data_dir": self.data_dir,
            "cache_max_age_hours": self.cache_max_age_hours,
            "default_window": self.default_window,
            "default_half_life": self.default_half_life,
            "default_stock_cap": self.default_stock_cap,
            "default_rebalance_threshold": self.default_rebalance_threshold,
            "default_output_dir": self.default_output_dir,
            "log_level": self.log_level,
        }

        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def ensure_dirs(self):
        """确保数据目录存在"""
        Path(self.data_dir).mkdir(parents=True, exist_ok=True)
        Path(self.default_output_dir).mkdir(parents=True, exist_ok=True)


# 默认配置实例
default_config = FundMonitorConfig.from_env()
default_config.ensure_dirs()
