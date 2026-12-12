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
        # 防幻觉配置
        "silence_rms_threshold": 0.0005,  # 低于此 RMS 视为静音，跳过转录（0=禁用）
        "flat_noise_cv_threshold": 0.1,  # 稳态噪声检测：能量变异系数低于此值则跳过（0=禁用）
        "cv_min_rms": 0.0005,            # 做 CV 检测的最低 RMS（过低直接归为静音）
        "hallucination_filter": True,    # 幻觉文本后处理过滤
        "no_speech_threshold": 0.7,      # Whisper 无语音判断阈值（默认 0.6，提高更激进）
        "hallucination_silence_threshold": 2.0,  # 跳过可能产生幻觉的静音间隙（秒，0=禁用）
    },
    "notes": {
        "model": "mlx-community/Qwen3-8B-4bit",
        "chunk_size": 3500,
        "temperature": 0.4,
    },
    "audio": {
        "sample_rate": 16000,
        "channels": 1,
        "device": "",                     # 设备名或 device_presets 的键；空 = 系统默认
        "device_presets": {               # 设备名集中配置，便于换机器/换麦克风
            "builtin": "",
            "wireless": "",
            "system_audio": "BlackHole 2ch",
        },
        "input_volume": 100,               # 录音前自动设置的输入音量（macOS）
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


def resolve_device(name: str | None):
    """把「设备名 / device_presets 键 / 空值」解析为 sounddevice 设备标识。

    - ""、None → None（使用系统默认设备）
    - "builtin" / "wireless" / "system_audio" → 对应 config.audio.device_presets 中的设备名
    - 其他字符串 → 原样作为设备名返回（可为设备索引的字符串形式）
    """
    if not name:
        return None
    presets = get("audio", "device_presets") or {}
    if isinstance(presets, dict) and name in presets and presets[name]:
        return presets[name]
    return name


def output_dir() -> Path:
    """输出根目录（相对项目根解析）"""
    d = Path(get("output", "dir") or "output")
    if not d.is_absolute():
        d = PROJECT_ROOT / d
    return d
