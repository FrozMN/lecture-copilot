#!/usr/bin/env python3
"""
config_utils.py — 配置文件加载（共享模块）

从项目根目录的 config.yaml 读取默认配置，命令行参数优先。
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.yaml"

_DEFAULTS = {
    "transcribe": {
        "model": "mlx-community/whisper-large-v3-turbo",
        "language": "zh",
        "chunk_seconds": 45,
        "initial_prompt": "",
    },
    "notes": {
        "model": "mlx-community/Qwen3-8B-4bit",
        "chunk_size": 3500,
        "temperature": 0.4,
    },
    "audio": {
        "sample_rate": 16000,
        "channels": 1,
        "device": "",
    },
    "output": {
        "dir": "output",
    },
}


def load_config() -> dict:
    """读取 config.yaml，与默认值做浅合并（section 级别）"""
    cfg = {k: dict(v) for k, v in _DEFAULTS.items()}
    if CONFIG_PATH.exists():
        try:
            import yaml
            user_cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
            for section, values in user_cfg.items():
                if isinstance(values, dict) and section in cfg:
                    cfg[section].update(values)
                elif isinstance(values, dict):
                    cfg[section] = values
        except Exception as e:
            print(f"[警告] config.yaml 读取失败，使用默认配置: {e}")
    return cfg


def get(section: str, key: str):
    """便捷读取单个配置项"""
    return load_config().get(section, {}).get(key)


def output_dir() -> Path:
    """输出根目录（相对项目根解析）"""
    d = Path(get("output", "dir") or "output")
    if not d.is_absolute():
        d = PROJECT_ROOT / d
    return d
