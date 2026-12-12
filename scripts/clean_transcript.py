#!/usr/bin/env python3
"""
clean_transcript.py — 转录文档后处理：生成「清洗版」

流程（与历史会话保持一致）：
    1. 读取 `output/<session>/<session>-转录.md`
    2. 对每个片段：去掉实时阶段的清洗标记 ［已清洗：…］，
       再执行一次 filter_hallucination_text()（叠加式清洗 + 语言过滤）
    3. 跳过/过滤标记块（> ⏭ / > ⚠）原样保留
    4. 输出 `<session>-转录-清洗版.md`：
         - 标题与音频文件行沿用原文
         - 模型行更新为「…｜叠加式清洗」

用法：
    python scripts/clean_transcript.py --session "课程名-第1讲"
    python scripts/clean_transcript.py --session "课程名-第1讲" --chunk 8 --dry-run
"""

import argparse
import math
import re
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config_utils import output_dir
from quality import _NON_TARGET_LANG_RE, filter_hallucination_text

# 实时阶段写入的清洗标记（后处理时需先移除，再重新清洗）
_MARKER_RE = re.compile(r"［已清洗[^］]*］")
# 片段标题行
_HEADING_RE = re.compile(r"^### (.*)$", re.MULTILINE)
# 标题中的音频区间：
_AUDIO_RANGE_RE = re.compile(r"\[音频 (\d{2}):(\d{2}):(\d{2})-(\d{2}):(\d{2}):(\d{2})\]")
_AUDIO_RANGE_FMT = "[音频 {start}-{end}]"


def _fmt_sec(seconds: float) -> str:
    """秒 → HH:MM:SS（与 record_and_transcribe.py 一致）"""
    m, sec = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}"


def read_wav_duration(wav_path: Path) -> float | None:
    """读取 WAV 实际时长（秒）；文件不存在/损坏时返回 None"""
    try:
        with wave.open(str(wav_path), "rb") as wf:
            return wf.getnframes() / float(wf.getframerate())
    except (FileNotFoundError, wave.Error, EOFError):
        return None


def fix_heading_audio_range(heading: str, wav_duration: float | None) -> str:
    """按 WAV 实际时长修正片段音频区间结束时间（尾段不足 8 分钟时使用）"""
    if wav_duration is None:
        return heading
    m = _AUDIO_RANGE_RE.search(heading)
    if not m:
        return heading
    end = int(m.group(4)) * 3600 + int(m.group(5)) * 60 + int(m.group(6))
    if end <= wav_duration:
        return heading
    start = f"{m.group(1)}:{m.group(2)}:{m.group(3)}"
    return heading[: m.start()] + _AUDIO_RANGE_FMT.format(
        start=start, end=_fmt_sec(math.ceil(wav_duration))) + heading[m.end():]


def split_document(text: str) -> tuple[str, list[tuple[str, str]]]:
    """拆分文档为 (前言, [(片段标题, 片段正文), ...])"""
    matches = list(_HEADING_RE.finditer(text))
    if not matches:
        return text, []
    preamble = text[: matches[0].start()]
    blocks: list[tuple[str, str]] = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[m.end():end].strip()
        blocks.append((m.group(1).strip(), body))
    return preamble, blocks


def build_preamble(raw_preamble: str, chunk_minutes: int, desc: str | None = None) -> str:
    """重建前言：标题/音频行沿用原文，模型行更新为清洗版标注

    desc: 自定义模型行描述（默认「准实时转录（N 分钟分块）｜叠加式清洗」）
    """
    lines = [ln for ln in raw_preamble.splitlines() if ln.strip()]
    title = next((ln for ln in lines if ln.startswith("# ")), "# 课堂转录")
    model_line = next((ln for ln in lines if ln.startswith("> 模型：")), "> 模型：")
    audio_line = next((ln for ln in lines if ln.startswith("> 音频文件：")), "")
    model = model_line.split("模型：", 1)[1].split(" · ", 1)[0] if "模型：" in model_line else ""

    if desc:
        suffix = desc
    elif chunk_minutes > 0:
        suffix = f"准实时转录（{chunk_minutes} 分钟分块）｜叠加式清洗"
    else:
        suffix = "准实时转录｜叠加式清洗"

    new_lines = [title, ""]
    for ln in lines:
        if ln.startswith("# "):
            continue
        if ln.startswith("> 模型："):
            new_lines.append(f"> 模型：{model} · {suffix}")
        elif ln.startswith("> "):
            new_lines.append(ln)      # 保留「音频文件」「原始音频」等元信息行
    new_lines.append("")
    new_lines.append("---")
    return "\n".join(new_lines) + "\n\n"


def clean_session(session: str, chunk_minutes: int = 8, dry_run: bool = False,
                  raw_path: Path | str | None = None, wav_path: Path | str | None = None,
                  clean_path: Path | str | None = None, desc: str | None = None) -> dict:
    """生成清洗版，返回统计信息

    默认处理 `<session>-转录.md` → `<session>-转录-清洗版.md`；
    可通过 raw_path/wav_path/clean_path 处理其他变体（如增强版转录）。
    """
    session_dir = output_dir() / session
    raw_path = Path(raw_path) if raw_path else session_dir / f"{session}-转录.md"
    clean_path = Path(clean_path) if clean_path else session_dir / f"{session}-转录-清洗版.md"
    if not raw_path.exists():
        raise FileNotFoundError(f"找不到原始转录：{raw_path}")

    raw_text = raw_path.read_text(encoding="utf-8")
    preamble, blocks = split_document(raw_text)
    wav_duration = read_wav_duration(Path(wav_path) if wav_path
                                     else session_dir / f"{session}.wav")

    kept = cleaned = filtered = skipped = realtime_filtered = 0
    out_blocks: list[str] = []

    for heading, body in blocks:
        heading = fix_heading_audio_range(heading, wav_duration)
        # 跳过 / 实时过滤标记块：原样保留
        if body.startswith("> ⏭"):
            skipped += 1
            out_blocks.append(f"### {heading}\n\n{body}\n\n")
            continue
        if body.startswith("> ⚠"):
            realtime_filtered += 1
            out_blocks.append(f"### {heading}\n\n{body}\n\n")
            continue

        stripped = _MARKER_RE.sub("", body).strip()
        bad, why, result = filter_hallucination_text(stripped)
        if bad:
            filtered += 1
            out_blocks.append(
                f"### {heading}\n\n> ⚠ 疑似幻觉已过滤：{why}\n> 原文：{stripped[:100]}\n\n"
            )
            continue
        if result != stripped:
            cleaned += 1
        else:
            kept += 1
        out_blocks.append(f"### {heading}\n\n{result}\n\n")

    new_preamble = build_preamble(preamble, chunk_minutes, desc=desc)
    clean_text = new_preamble + "".join(out_blocks)
    if not clean_text.endswith("\n\n"):
        clean_text = clean_text.rstrip("\n") + "\n\n"

    residue = len(_NON_TARGET_LANG_RE.findall(clean_text))
    stats = {
        "session": session,
        "kept": kept,
        "cleaned": cleaned,
        "filtered": filtered,
        "skipped": skipped,
        "realtime_filtered": realtime_filtered,
        "chars_before": len(raw_text),
        "chars_after": len(clean_text),
        "non_target_residue": residue,
        "path": clean_path,
        "text": clean_text,
    }
    if not dry_run:
        clean_path.write_text(clean_text, encoding="utf-8")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="转录文档后处理：生成清洗版")
    parser.add_argument("--session", required=True, help="会话名称（output 下的目录名）")
    parser.add_argument("--chunk", type=int, default=8, help="分块分钟数（写入标题，默认 8）")
    parser.add_argument("--dry-run", action="store_true", help="只统计不写文件")
    parser.add_argument("--input", help="输入转录文件（默认 <session>-转录.md）")
    parser.add_argument("--wav", help="用于尾段时长修正的 WAV（默认 <session>.wav）")
    parser.add_argument("--output", help="输出清洗版路径（默认 <session>-转录-清洗版.md）")
    parser.add_argument("--desc", help="模型行自定义描述（如「后处理增强…｜叠加式清洗」）")
    args = parser.parse_args()

    stats = clean_session(args.session, chunk_minutes=args.chunk, dry_run=args.dry_run,
                          raw_path=args.input, wav_path=args.wav,
                          clean_path=args.output, desc=args.desc)
    print(f"清洗完成：{stats['session']}")
    print(f"  保留 {stats['kept']} | 清洗 {stats['cleaned']} | 过滤 {stats['filtered']} "
          f"| 跳过 {stats['skipped']} | 实时已过滤 {stats['realtime_filtered']}")
    print(f"  字数 {stats['chars_before']} → {stats['chars_after']}"
          f"（Python len，含标题行）；非目标语言残留 {stats['non_target_residue']}")
    print(f"  {'[dry-run] ' if args.dry_run else ''}输出：{stats['path']}")


if __name__ == "__main__":
    main()
