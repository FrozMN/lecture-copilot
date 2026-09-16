#!/usr/bin/env python3
"""
audio_utils.py — 音频加载与环境准备（共享模块）

核心职责：
1. 将 imageio-ffmpeg 提供的静态 ffmpeg 注入 PATH（mlx-whisper 依赖）
2. 提供 WAV 直读（标准库，不依赖 ffmpeg）与其他格式的统一加载
3. 中文标点/文本清理辅助

这样即使 macOS 没装 Homebrew/ffmpeg，也能完整工作。
"""

import os
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000


def ensure_ffmpeg_on_path() -> str:
    """将 imageio-ffmpeg 内置的静态 ffmpeg 目录加入 PATH，返回其路径"""
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        bin_dir = str(Path(exe).parent)
        if bin_dir not in os.environ.get("PATH", ""):
            os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")
        # mlx-whisper 通过 subprocess 调用 "ffmpeg"，因此需要该名称可执行
        ffmpeg_name = Path(bin_dir) / "ffmpeg"
        if not ffmpeg_name.exists():
            try:
                ffmpeg_name.symlink_to(exe)
            except OSError:
                pass
        return exe
    except Exception:
        return ""


def load_audio(path: str | Path, sr: int = SAMPLE_RATE) -> np.ndarray:
    """
    加载音频为 float32 单声道 numpy 数组（[-1, 1]）。

    - WAV: 标准库 wave 直读（无 ffmpeg 依赖），必要时线性重采样
    - 其他格式: 交给 ffmpeg（经 ensure_ffmpeg_on_path 注入）
    """
    path = Path(path)
    suffix = path.suffix.lower()

    if suffix == ".wav":
        try:
            return _load_wav_stdlib(path, sr)
        except Exception:
            pass  # 异常 WAV 回退到 ffmpeg

    return _load_with_ffmpeg(path, sr)


def _load_wav_stdlib(path: Path, sr: int) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if sampwidth == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 3:
        # 24-bit PCM
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        data = (
            b[:, 0].astype(np.int32)
            | (b[:, 1].astype(np.int32) << 8)
            | (b[:, 2].astype(np.int32) << 16)
        )
        data = np.where(data >= 1 << 23, data - (1 << 24), data).astype(np.float32) / float(1 << 23)
    elif sampwidth == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

    if n_channels > 1:
        data = data.reshape(-1, n_channels).mean(axis=1)

    if framerate != sr:
        data = _resample_linear(data, framerate, sr)

    return data.astype(np.float32)


def _load_with_ffmpeg(path: Path, sr: int) -> np.ndarray:
    exe = ensure_ffmpeg_on_path()
    if not exe:
        raise RuntimeError(
            f"需要 ffmpeg 加载 {path.suffix} 格式但不可用。"
            "请显式使用 .wav 格式，或安装 imageio-ffmpeg。"
        )
    import subprocess

    cmd = [
        exe, "-v", "error",
        "-i", str(path),
        "-f", "f32le",
        "-ac", "1",
        "-ar", str(sr),
        "pipe:1",
    ]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.float32).copy()


def _resample_linear(data: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr:
        return data
    duration = len(data) / src_sr
    n_dst = int(round(duration * dst_sr))
    if n_dst <= 0:
        return np.zeros(0, dtype=np.float32)
    x_src = np.linspace(0, duration, num=len(data), endpoint=False)
    x_dst = np.linspace(0, duration, num=n_dst, endpoint=False)
    return np.interp(x_dst, x_src, data).astype(np.float32)


def save_wav(path: str | Path, audio: np.ndarray, sr: int = SAMPLE_RATE) -> None:
    """保存 float32/int16 数组为 16-bit WAV"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if audio.dtype != np.int16:
        audio = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(audio.tobytes())
