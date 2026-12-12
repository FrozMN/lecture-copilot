#!/usr/bin/env python3
"""
setup_check.py — 环境自检

检查项：
1. Python 版本与关键依赖
2. ffmpeg 可用性（静态二进制）
3. 模型缓存状态（whisper / Qwen3）
4. 音频输入设备
5. 目录结构
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

OK, WARN, FAIL = "✅", "⚠️ ", "❌"


def check_python():
    v = sys.version_info
    status = OK if v >= (3, 10) else FAIL
    print(f"{status} Python {v.major}.{v.minor}.{v.micro}")


def check_packages():
    pkgs = ["mlx_whisper", "mlx_lm", "sounddevice", "numpy", "pypdf", "yaml"]
    for p in pkgs:
        try:
            __import__(p)
            print(f"{OK} 依赖 {p}")
        except ImportError as e:
            print(f"{FAIL} 依赖 {p} 缺失: {e}")


def check_ffmpeg():
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        print(f"{OK} ffmpeg 静态二进制: {exe}")
    except Exception as e:
        print(f"{WARN} ffmpeg 不可用（MP3/M4A 无法转录，WAV 不受影响）: {e}")


def check_models():
    cache = Path.home() / ".cache" / "huggingface" / "hub"
    for name, label in [
        ("models--mlx-community--whisper-large-v3-turbo", "Whisper large-v3-turbo (~1.5GB)"),
        ("models--mlx-community--Qwen3-8B-4bit", "Qwen3-8B-4bit (~4.5GB)"),
    ]:
        p = cache / name
        if p.exists():
            # 只统计真实文件，跳过指向 blobs 的符号链接避免重复计数
            seen = set()
            total = 0
            for f in p.rglob("*"):
                if f.is_file() and not f.is_symlink():
                    real = f.resolve()
                    if real not in seen:
                        seen.add(real)
                        total += f.stat().st_size
            size = total / 1e9
            print(f"{OK} {label} 已缓存（{size:.1f}GB）")
        else:
            print(f"{WARN} {label} 未下载。运行: HF_ENDPOINT=https://hf-mirror.com "
                  f"python -c \"from huggingface_hub import snapshot_download; "
                  f"snapshot_download('{name.replace('models--mlx-community--', 'mlx-community/')}')\"")


def check_audio_devices():
    try:
        import sounddevice as sd
        devices = sd.query_devices()
        inputs = [d for d in devices if d["max_input_channels"] > 0]
        if inputs:
            default = sd.query_devices(kind="input")
            print(f"{OK} 音频输入设备 {len(inputs)} 个，系统默认: {default['name']}")
            for d in inputs[:8]:
                print(f"    - {d['name']}（{d['max_input_channels']} 声道）")
        else:
            print(f"{FAIL} 未检测到输入设备")
        # 设备名集中维护在 config.yaml，便于换机器/换麦克风
        try:
            from config_utils import load_config, resolve_device
            audio = load_config().get("audio", {})
            presets = audio.get("device_presets") or {}
            configured = audio.get("device") or ""
            resolved = resolve_device(configured)
            print(f"{OK} config.audio.device = {configured or '(空 → 系统默认)'}"
                  f"（解析为: {resolved or '系统默认设备'}）")
            if presets:
                pairs = ", ".join(f"{k}={v or '(未设置)'}" for k, v in presets.items())
                print(f"    设备预设: {pairs}")
        except Exception as e:
            print(f"{WARN} 读取 config 设备配置失败: {e}")
    except Exception as e:
        print(f"{FAIL} 音频设备查询失败: {e}")


def main():
    print("=" * 50)
    print("Lecture Copilot 环境自检")
    print("=" * 50)
    check_python()
    print()
    print("── 依赖 ──")
    check_packages()
    print()
    print("── 音频环境 ──")
    check_ffmpeg()
    check_audio_devices()
    print()
    print("── 模型缓存 ──")
    check_models()
    print()
    print("提示：首次录音需在「系统设置 → 隐私与安全性 → 麦克风」授权终端。")


if __name__ == "__main__":
    main()
