#!/usr/bin/env python3
"""
postprocess_transcribe.py — 录音后处理 + 二次转录（低电平录音增强版转录）

流程：
    1. 读取会话原始 WAV（16-bit PCM）
    2. 后处理增强：高通滤波（默认 120 Hz）+ RMS 归一化（默认 0.02）
       输出 `<session>-增强.wav`
    3. 按分块（默认 480s，与准实时转录一致）二次转录：
       音频预检（静音/稳态噪声）→ mlx-whisper（同一防幻觉参数）→ 文本过滤
    4. 写入 `<session>-转录-增强版.md`（结构与实时转录一致）

用途：无线麦等低电平录音（RMS ≈ -46 dBFS）直接转录错字多，
      后处理后可读性明显提升（实测 +12 dB 增益）。

用法：
    python scripts/postprocess_transcribe.py --session "课程名-第1讲" \
        --prompt "术语1 术语2"
"""

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_utils import ensure_ffmpeg_on_path
from config_utils import load_config, output_dir
from enhance_audio import enhance, load_wav, save_wav
from quality import check_audio, filter_hallucination_text

ensure_ffmpeg_on_path()

CONFIG = load_config()
SAMPLE_RATE = CONFIG["audio"]["sample_rate"]


def _fmt(sec: float) -> str:
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def transcribe_chunk(audio: np.ndarray, model: str, language: str, prompt: str,
                     quality_cfg: dict) -> str:
    import mlx_whisper
    result = mlx_whisper.transcribe(
        audio,
        path_or_hf_repo=model,
        language=language,
        initial_prompt=prompt or None,
        condition_on_previous_text=False,
        hallucination_silence_threshold=quality_cfg.get("hallucination_silence_threshold") or None,
        no_speech_threshold=quality_cfg.get("no_speech_threshold", 0.7),
        compression_ratio_threshold=2.4,
        logprob_threshold=-1.0,
    )
    return result.get("text", "").strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="录音后处理 + 二次转录（增强版）")
    parser.add_argument("--session", required=True, help="会话名称（output 下的目录名）")
    parser.add_argument("--chunk", type=int, default=480, help="分块秒数（默认 480，与实时转录一致）")
    parser.add_argument("--language", default=CONFIG["transcribe"]["language"])
    parser.add_argument("--model", default=CONFIG["transcribe"]["model"])
    parser.add_argument("--prompt", default="", help="初始提示词（课程术语）")
    parser.add_argument("--cutoff", type=float, default=120.0, help="高通截止 Hz（默认 120）")
    parser.add_argument("--target-rms", type=float, default=0.02, help="目标 RMS（默认 0.02）")
    parser.add_argument("--max-gain-db", type=float, default=30.0, help="最大增益 dB")
    args = parser.parse_args()

    session_dir = output_dir() / args.session
    wav_path = session_dir / f"{args.session}.wav"
    enhanced_path = session_dir / f"{args.session}-增强.wav"
    md_path = session_dir / f"{args.session}-转录-增强版.md"
    if not wav_path.exists():
        raise FileNotFoundError(f"找不到 WAV：{wav_path}")

    x, sr = load_wav(wav_path)
    y, st = enhance(x, sr, cutoff=args.cutoff, target_rms=args.target_rms,
                    max_gain_db=args.max_gain_db)
    save_wav(enhanced_path, y, sr)
    print(f"后处理: RMS {st['rms_before']:.5f} → {st['rms_after']:.5f}"
          f"（+{st['gain_db']:.1f} dB，高通 {st['cutoff']:.0f} Hz，"
          f"削波样本 {st['clipped_samples']}）")
    print(f"增强音频: {enhanced_path}")

    quality_cfg = dict(CONFIG["transcribe"])
    quality_cfg["chunk_seconds"] = args.chunk
    total = len(y) / sr
    offsets = [i * args.chunk for i in range(int(np.ceil(total / args.chunk)))]
    chunk_frames = int(args.chunk * sr)

    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# 课堂转录 — {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n")
        f.write(f"> 模型：{args.model} · 后处理增强（高通 {args.cutoff:.0f}Hz + RMS "
                f"{st['rms_after']:.3f}）· {args.chunk // 60} 分钟分块\n")
        f.write(f"> 音频文件：`{enhanced_path.name}`\n")
        f.write(f"> 原始音频：`{wav_path.name}`（RMS {st['rms_before']:.5f} → 增益 +{st['gain_db']:.1f} dB）\n\n---\n\n")

    skipped = filtered = 0
    for idx, off in enumerate(offsets, 1):
        chunk = y[int(off * sr): int((off + args.chunk) * sr)]
        if len(chunk) == 0:
            continue
        ts = datetime.now().strftime("%H:%M:%S")
        seg_tag = f" [音频 {_fmt(off)}-{_fmt(off + args.chunk)}]"
        skip, reason = check_audio(chunk, sr=sr,
                                   rms_threshold=quality_cfg.get("silence_rms_threshold", 0.0005),
                                   cv_threshold=quality_cfg.get("flat_noise_cv_threshold", 0.1),
                                   cv_min_rms=quality_cfg.get("cv_min_rms", 0.0005))
        with open(md_path, "a", encoding="utf-8") as f:
            f.write(f"### [{ts}] 段 {idx}{seg_tag}\n\n")
            if skip:
                skipped += 1
                f.write(f"> ⏭ 跳过：{reason}\n\n")
                print(f"[{ts}] 第{idx}段{seg_tag} ⏭ 跳过（{reason}）")
                continue
        t0 = time.time()
        try:
            text = transcribe_chunk(chunk, args.model, args.language, args.prompt, quality_cfg)
        except Exception as e:
            text = f"[转录错误: {e}]"
        bad, why, cleaned = filter_hallucination_text(text)
        if bad:
            filtered += 1
            with open(md_path, "a", encoding="utf-8") as f:
                f.write(f"> ⚠ 疑似幻觉已过滤：{why}\n> 原文：{text[:100]}\n\n")
            print(f"[{ts}] 第{idx}段{seg_tag} ⚠ 过滤（{why}）")
        else:
            with open(md_path, "a", encoding="utf-8") as f:
                f.write(f"{cleaned}\n\n")
            print(f"[{ts}] 第{idx}段{seg_tag} ({time.time() - t0:.1f}s): {cleaned[:70]}...")

    md_len = len(md_path.read_text(encoding="utf-8"))
    print(f"\n✅ 增强版转录完成: {md_path}")
    print(f"   字数 {md_len} | 跳过 {skipped} | 过滤 {filtered}")


if __name__ == "__main__":
    main()
