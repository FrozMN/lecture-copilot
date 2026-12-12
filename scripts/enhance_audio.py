#!/usr/bin/env python3
"""
enhance_audio.py — 录音后处理：高通滤波 + RMS 归一化（低电平录音增强）

背景：
    USB 无线麦/耳麦等设备接入时电平可能偏低（实测 RMS 可低至 ≈ -46 dBFS，
    比内建麦克风低 10~15 dB），直接转录错字多、断句差。
    本脚本做两步轻量增强（不引入降噪，历史实验证明降噪/去混响对转录有害）：
      1. 去直流 + 高通滤波（默认 120 Hz，滤除低频隆隆声）
      2. RMS 归一化到目标电平（默认 0.02 ≈ -34 dBFS），并限制最大增益
      3. 峰值限幅（避免削波）

用法：
    python scripts/enhance_audio.py 输入.wav -o 输出.wav
    python scripts/enhance_audio.py 输入.wav -o 输出.wav --cutoff 80 --target-rms 0.02
"""

import argparse
import sys
import wave
from pathlib import Path

import numpy as np
from scipy.signal import butter, filtfilt


def _db(x: float) -> float:
    return 20 * np.log10(max(float(x), 1e-12))


def load_wav(path: Path) -> tuple[np.ndarray, int]:
    """读取 16-bit PCM WAV，多声道取均值，返回 (float32 [-1,1], sr)"""
    with wave.open(str(path)) as w:
        sr = w.getframerate()
        n = w.getnframes()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        raw = w.readframes(n)
    if sw != 2:
        raise ValueError(f"仅支持 16-bit PCM，当前 sampwidth={sw*8} bit")
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


def save_wav(path: Path, x: np.ndarray, sr: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x, -1.0, 1.0) * 32767).astype(np.int16).tobytes())


def highpass(x: np.ndarray, sr: int, cutoff: float) -> np.ndarray:
    """4 阶 Butterworth 高通（零相位 filtfilt）"""
    if cutoff <= 0:
        return x
    nyq = sr / 2.0
    b, a = butter(4, min(cutoff / nyq, 0.99), btype="high")
    return filtfilt(b, a, x)


def enhance(x: np.ndarray, sr: int, cutoff: float = 120.0,
            target_rms: float = 0.02, max_gain_db: float = 30.0) -> dict:
    """执行增强，返回 (增强后音频, 统计信息)"""
    x = x - float(np.mean(x))
    y = highpass(x, sr, cutoff)
    rms_before = float(np.sqrt(np.mean(y ** 2)))
    gain = target_rms / max(rms_before, 1e-9)
    gain = min(gain, 10 ** (max_gain_db / 20))
    y = y * gain
    # 峰值削波：低电平录音中偶发爆音/脉冲不宜参与"整体增益回落"，
    # 直接硬限幅（只影响个别爆音样本）以保证语音部分的增益。
    clipped = int(np.sum(np.abs(y) > 0.99))
    y = np.clip(y, -0.99, 0.99)
    peak = float(np.abs(y).max())
    rms_after = float(np.sqrt(np.mean(y ** 2)))
    return y, {
        "rms_before": rms_before,
        "rms_after": rms_after,
        "gain_db": _db(gain),
        "peak": peak,
        "clipped_samples": clipped,
        "cutoff": cutoff,
        "sr": sr,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="录音后处理：高通 + RMS 归一化")
    parser.add_argument("input", help="输入 WAV（16-bit PCM）")
    parser.add_argument("-o", "--output", required=True, help="输出 WAV")
    parser.add_argument("--cutoff", type=float, default=120.0, help="高通截止频率 Hz（默认 120）")
    parser.add_argument("--target-rms", type=float, default=0.02, help="目标 RMS（默认 0.02 ≈ -34 dBFS）")
    parser.add_argument("--max-gain-db", type=float, default=30.0, help="最大增益 dB（默认 30）")
    args = parser.parse_args()

    x, sr = load_wav(Path(args.input))
    y, st = enhance(x, sr, cutoff=args.cutoff, target_rms=args.target_rms,
                    max_gain_db=args.max_gain_db)
    save_wav(Path(args.output), y, sr)

    print(f"输入: {args.input}  ({len(x)/sr:.1f}s, {sr} Hz)")
    print(f"  高通: {st['cutoff']:.0f} Hz | RMS {_db(st['rms_before']):.1f} → "
          f"{_db(st['rms_after']):.1f} dBFS | 增益 +{st['gain_db']:.1f} dB | peak {st['peak']:.3f}"
          f" | 削波样本 {st['clipped_samples']}")
    print(f"输出: {args.output}")


if __name__ == "__main__":
    main()
