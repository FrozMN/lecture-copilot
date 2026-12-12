#!/usr/bin/env python3
"""
pause_segment.py — 基于静音停顿的智能语音段切分

动机：
    固定时长分块（45s / 8min）会在句子中间切断，破坏语义单元；
    而真实讲话有自然的停顿（句间、段间）。按停顿切分可得到：
      1. 语义完整的段落（不切断句子）
      2. 段间天然静音间隔（Whisper 处理更准确）
      3. 更精确的时间定位

用法：
    python scripts/pause_segment.py <wav文件> [--dry-run]

作为模块：
    from pause_segment import segment_by_silence
    segments = segment_by_silence(audio)  # [(start_s, end_s), ...]
"""

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_utils import load_audio

SAMPLE_RATE = 16000


def compute_frame_energy(audio: np.ndarray, sr: int = SAMPLE_RATE,
                         frame_ms: int = 30, hop_ms: int = 10) -> np.ndarray:
    """短时能量（RMS）序列"""
    frame = int(frame_ms * sr / 1000)
    hop = int(hop_ms * sr / 1000)
    n_frames = max(1, (len(audio) - frame) // hop + 1)
    energies = np.empty(n_frames, dtype=np.float64)
    for i in range(n_frames):
        seg = audio[i * hop: i * hop + frame]
        energies[i] = np.sqrt(np.mean(seg.astype(np.float64) ** 2) + 1e-12)
    return energies


def segment_by_silence(audio: np.ndarray, sr: int = SAMPLE_RATE,
                       silence_rel_threshold: float = 0.15,
                       silence_abs_floor: float = 0.0005,
                       min_silence_s: float = 0.6,
                       min_segment_s: float = 4.0,
                       max_segment_s: float = 90.0,
                       pad_s: float = 0.25) -> list[tuple[float, float]]:
    """
    基于静音停顿切分语音段。

    参数：
        silence_rel_threshold: 静音判定阈值 = 能量中位数 × 该系数（相对，自适应录音）
        silence_abs_floor:     绝对下限（防止把整段都当静音）
        min_silence_s:         多长的静音算"停顿切分点"
        min_segment_s:         语音段短于此时合并
        max_segment_s:         语音段长于此时强制切分（防超长）
        pad_s:                 段边界前后保留的 padding

    返回：[ (start_s, end_s), ... ] 按时间排序
    """
    hop_s = 0.01
    energies = compute_frame_energy(audio, sr)
    if len(energies) == 0:
        return []

    # 自适应阈值：能量中位数的一部分（中位数受静音主导，×系数≈语音下限）
    threshold = max(silence_abs_floor, float(np.median(energies)) * silence_rel_threshold)
    is_silence = energies < threshold

    # 找连续静音区间的中心作为切分点
    min_sil_frames = int(min_silence_s / hop_s)
    cuts = []
    i = 0
    while i < len(is_silence):
        if is_silence[i]:
            j = i
            while j < len(is_silence) and is_silence[j]:
                j += 1
            if (j - i) >= min_sil_frames:
                cuts.append((i + j) / 2 * hop_s)   # 静音区间中点
            i = j
        else:
            i += 1

    # 用切分点把音频切成段
    total_s = len(audio) / sr
    boundaries = [0.0] + cuts + [total_s]
    segments = []
    for a, b in zip(boundaries[:-1], boundaries[1:]):
        if b - a < 0.5:
            continue
        segments.append([a, b])

    # 合并过短段（与前一段合并）
    merged = []
    for seg in segments:
        if merged and (seg[1] - seg[0]) < min_segment_s:
            merged[-1][1] = seg[1]
        else:
            merged.append(seg)
    # 前一段过短时并入后一段
    if len(merged) >= 2 and (merged[0][1] - merged[0][0]) < min_segment_s:
        merged[1][0] = merged[0][0]
        merged.pop(0)

    # 拆分超长段
    final = []
    for a, b in merged:
        while (b - a) > max_segment_s:
            final.append([a, a + max_segment_s])
            a += max_segment_s
        final.append([a, b])

    # 加 padding（不越界）
    result = []
    for a, b in final:
        result.append((max(0.0, a - pad_s), min(total_s, b + pad_s)))
    return result


def main():
    parser = argparse.ArgumentParser(description="基于静音停顿的智能语音段切分")
    parser.add_argument("input", help="WAV 文件")
    parser.add_argument("--min-silence", type=float, default=0.6, help="最短停顿（秒）")
    parser.add_argument("--max-segment", type=float, default=90.0, help="最长段（秒）")
    parser.add_argument("--dry-run", action="store_true", help="只显示切分统计，不转录")
    args = parser.parse_args()

    audio = load_audio(args.input)
    total_s = len(audio) / SAMPLE_RATE
    segments = segment_by_silence(audio, sr=SAMPLE_RATE,
                                  min_silence_s=args.min_silence,
                                  max_segment_s=args.max_segment)

    durations = [b - a for a, b in segments]
    print(f"文件: {Path(args.input).name}")
    print(f"总时长: {total_s/60:.1f} 分钟")
    print(f"切分出 {len(segments)} 个语音段")
    print(f"段长: 最短 {min(durations):.1f}s / 平均 {np.mean(durations):.1f}s / 最长 {max(durations):.1f}s")
    print()
    # 显示前 15 段与分布
    print("前 15 段:")
    for i, (a, b) in enumerate(segments[:15], 1):
        print(f"  [{i:>3}] {a:7.1f}s - {b:7.1f}s  ({b-a:5.1f}s)")
    if not args.dry_run and len(segments) > 15:
        print(f"  ... 共 {len(segments)} 段")


if __name__ == "__main__":
    main()
