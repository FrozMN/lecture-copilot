#!/usr/bin/env python3
"""
transcribe_file.py — 批量转录音频/视频文件（含 OBS 多音轨录制支持）

两种用途：
  1. 普通音频文件（wav/mp3/m4a/flac...）— 直接转录
  2. 多音轨文件（OBS 录制的 mkv/mp4/mov）— 按音轨分离后逐轨转录，
     输出带 [轨道标签] 标注的文档（如 OBS 双轨：麦克风 / 桌面音频）

用法：
    # 基础：转录整个文件（所有音轨）
    python scripts/transcribe_file.py recording.mkv --session "思政课"

    # 自定义轨道标签
    python scripts/transcribe_file.py recording.mkv --session "思政课" \
        --labels "现场,旁白"

    # 只转录指定音轨（0 起始）
    python scripts/transcribe_file.py recording.mkv --session "思政课" --track 0

    # 普通音频
    python scripts/transcribe_file.py lecture.mp3 --session "讲座"

OBS 使用提示：
    在 OBS「设置 → 输出 → 录像」中选择 mkv 格式（多音轨支持好），
    并在「高级 → 音频」中为不同音源指定不同音轨号（如 1=麦克风, 2=桌面音频）。
"""

import argparse
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from audio_utils import ensure_ffmpeg_on_path
from config_utils import load_config, output_dir
from quality import check_audio, filter_hallucination_text

SAMPLE_RATE = 16000


# ── ffmpeg 工具 ───────────────────────────────────────

def get_ffmpeg() -> str:
    exe = ensure_ffmpeg_on_path()
    if not exe or not Path(exe).exists():
        raise RuntimeError("ffmpeg 不可用（imageio-ffmpeg 未安装？）")
    return exe


def probe_audio_tracks(path: Path) -> list[dict]:
    """探测文件中的音频轨（用 ffmpeg -i 的 stderr 输出解析，无需 ffprobe）

    返回：[{"index": 0, "codec": "aac", "channels": "stereo"}, ...]
    """
    ffmpeg = get_ffmpeg()
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(path)],
        capture_output=True, text=True,
    )
    tracks = []
    for line in proc.stderr.splitlines():
        m = re.search(r"Stream #0:(\d+)(?:\[[^\]]*\])?.*?: Audio: (\w+).*?(?:, (mono|stereo|\d+ channels))?", line)
        if m:
            tracks.append({
                "index": len(tracks),
                "stream_id": int(m.group(1)),
                "codec": m.group(2),
                "channels": m.group(3) or "?",
            })
    return tracks


def extract_track(path: Path, track_index: int) -> np.ndarray:
    """提取指定音轨为 float32 单声道 16kHz numpy 数组"""
    ffmpeg = get_ffmpeg()
    cmd = [
        ffmpeg, "-v", "error",
        "-i", str(path),
        "-map", f"0:a:{track_index}",
        "-f", "f32le", "-ac", "1", "-ar", str(SAMPLE_RATE),
        "pipe:1",
    ]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.float32).copy()


# ── 转录核心 ──────────────────────────────────────────

def transcribe_audio(audio: np.ndarray, model: str, language: str,
                     quality_cfg: dict, initial_prompt: str = "",
                     segments: list[tuple[float, float]] | None = None) -> list[dict]:
    """转录音频，返回 [{text, skipped, reason, start, end}, ...]

    segments=None 时使用固定分块（chunk_seconds）；
    传入 segments（如停顿时长切分结果）时按给定分段转录。
    """
    import mlx_whisper

    total_s = len(audio) / SAMPLE_RATE
    if segments is None:
        chunk_s = quality_cfg.get("chunk_seconds", 45)
        segments = [(float(i), float(min(i + chunk_s, total_s)))
                    for i in range(0, int(total_s), chunk_s)]

    results = []
    for (start_s, end_s) in segments:
        seg = audio[int(start_s * SAMPLE_RATE):int(end_s * SAMPLE_RATE)]
        if len(seg) < SAMPLE_RATE:   # 跳过不足 1s 的段
            continue

        # 层 1/2：音频预检
        skip, reason = check_audio(
            seg, sr=SAMPLE_RATE,
            rms_threshold=quality_cfg.get("silence_rms_threshold", 0.0005),
            cv_threshold=quality_cfg.get("flat_noise_cv_threshold", 0.1),
            cv_min_rms=quality_cfg.get("cv_min_rms", 0.0005),
        )
        if skip:
            results.append({"text": "", "skipped": True, "reason": reason,
                            "start": start_s, "end": end_s})
            continue

        # 层 3：转录
        try:
            r = mlx_whisper.transcribe(
                seg,
                path_or_hf_repo=model,
                language=language,
                initial_prompt=initial_prompt or None,
                condition_on_previous_text=False,
                hallucination_silence_threshold=quality_cfg.get("hallucination_silence_threshold") or None,
                no_speech_threshold=quality_cfg.get("no_speech_threshold", 0.7),
                compression_ratio_threshold=2.4,
                logprob_threshold=-1.0,
            )
            text = r.get("text", "").strip()
        except Exception as e:
            text = f"[转录错误: {e}]"

        # 层 4：文本幻觉过滤（带清洗）
        if quality_cfg.get("hallucination_filter", True) and not text.startswith("[转录错误"):
            bad, why, cleaned = filter_hallucination_text(text)
            if bad:
                results.append({"text": text, "skipped": True, "reason": f"疑似幻觉：{why}",
                                "start": start_s, "end": end_s})
                continue
            text = cleaned

        results.append({"text": text, "skipped": False, "reason": "",
                        "start": start_s, "end": end_s})

    return results


def format_timestamp(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


# ── 主流程 ────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="批量转录音频/视频文件（支持 OBS 多音轨）")
    parser.add_argument("input", help="输入文件（音频或视频）")
    parser.add_argument("--session", required=True, help="会话名称（输出文件名）")
    parser.add_argument("--labels", default="", help="轨道标签，逗号分隔（如 '现场,旁白'）")
    parser.add_argument("--track", type=int, default=None, help="只转录指定音轨（0 起始）")
    parser.add_argument("--language", default=None, help="语言（默认读 config）")
    parser.add_argument("--model", default=None, help="mlx-whisper 模型（默认读 config）")
    parser.add_argument("--prompt", default="", help="初始提示词（专业术语）")
    parser.add_argument("--pause-segment", action="store_true",
                        help="使用停顿时长切分替代固定分块（实验验证质量更优：内容 +54%%）")
    args = parser.parse_args()

    cfg = load_config()
    quality_cfg = dict(cfg["transcribe"])
    model = args.model or cfg["transcribe"]["model"]
    language = args.language or cfg["transcribe"]["language"]

    input_path = Path(args.input).expanduser().resolve()
    if not input_path.exists():
        print(f"❌ 文件不存在: {input_path}")
        sys.exit(1)

    # 探测音轨
    tracks = probe_audio_tracks(input_path)
    if not tracks:
        print("❌ 未检测到音频轨")
        sys.exit(1)

    if args.track is not None:
        tracks = [t for t in tracks if t["index"] == args.track]
        if not tracks:
            print(f"❌ 音轨 {args.track} 不存在（共 {len(probe_audio_tracks(input_path))} 轨）")
            sys.exit(1)

    labels = [l.strip() for l in args.labels.split(",") if l.strip()]
    multi = len(tracks) > 1

    print(f"""
╔══════════════════════════════════════════════════╗
║  Lecture Copilot — 文件批量转录                   ║
╠══════════════════════════════════════════════════╣
║  输入: {input_path.name[:40]:<41}║
║  音轨: {len(tracks)} 个{'（多轨模式）' if multi else ''}{'':<30}║
║  模型: {model[:40]:<41}║
╚══════════════════════════════════════════════════╝
""")

    # 输出
    out_dir = output_dir() / args.session
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / f"{args.session}-转录.md"

    # 逐轨转录
    all_results = []   # [(label, results, duration)]
    for i, t in enumerate(tracks):
        label = labels[i] if i < len(labels) else (f"轨{t['index'] + 1}" if multi else "")
        print(f"[轨 {t['index']}] {label or '默认'} ({t['codec']}, {t['channels']}) 提取中...")
        audio = extract_track(input_path, t["index"])
        duration = len(audio) / SAMPLE_RATE
        print(f"[轨 {t['index']}] 时长达 {format_timestamp(duration)}，开始转录...")
        # 分段模式：停顿时长切分 或 固定分块
        if args.pause_segment:
            from pause_segment import segment_by_silence
            segs = segment_by_silence(audio, sr=SAMPLE_RATE)
            print(f"[轨 {t['index']}] 停顿时长切分: {len(segs)} 个自然段")
        else:
            segs = None
        results = transcribe_audio(audio, model, language, quality_cfg, args.prompt,
                                   segments=segs)
        all_results.append((label, results, duration))
        n_skip = sum(r["skipped"] for r in results)
        print(f"[轨 {t['index']}] 完成：{len(results)} 段（跳过/过滤 {n_skip}）")

    # 写文档
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# 转录 — {args.session}\n\n")
        f.write(f"> 来源文件：`{input_path.name}`\n")
        f.write(f"> 模型：{model} · 分块 {quality_cfg.get('chunk_seconds', 45)}s\n")
        if multi:
            f.write(f"> 音轨：{', '.join(f'{i+1}:{lbl or chr(0x8f68)}' for i, (lbl, _, _) in enumerate(all_results))}\n")
        f.write(f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n---\n\n")

        for i, (label, results, duration) in enumerate(all_results):
            tag = f" [{label}]" if (multi and label) else ""
            f.write(f"## 音轨 {i + 1}：{label or '默认'}\n\n")
            for r in results:
                t0 = r.get("start", 0.0)
                t1 = r.get("end", 0.0)
                if r["skipped"]:
                    f.write(f"### [{format_timestamp(t0)}-{format_timestamp(t1)}]{tag}\n\n"
                            f"> ⏭ 跳过：{r['reason']}\n\n")
                else:
                    f.write(f"### [{format_timestamp(t0)}-{format_timestamp(t1)}]{tag}\n\n"
                            f"{r['text']}\n\n")

    print(f"""
✅ 完成
   转录: {md_path}
""")


if __name__ == "__main__":
    main()
