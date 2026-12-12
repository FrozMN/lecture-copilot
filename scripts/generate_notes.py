#!/usr/bin/env python3
"""
generate_notes.py — 基于转录 + 课件生成本地笔记（完全本地，无云端 API）

功能：
1. 读取课堂转录 Markdown（由 record_and_transcribe.py 生成）
2. 提取课件文件内容（PDF / 文本 / Markdown）
3. 使用本地 Qwen3（mlx-lm）生成结构化笔记
4. 输出 Markdown 笔记（无 YAML frontmatter，可直接用于任意笔记软件）

长文本策略：转录内容按段分块 → map-reduce 摘要 → 合并为最终笔记

用法：
    python scripts/generate_notes.py \\
        --transcript "output/课程名/课程名-转录.md" \\
        --slides "~/path/to/课件.pdf" \\
        --course "固体物理学"
"""

import argparse
import re
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from config_utils import load_config

CONFIG = load_config()
DEFAULT_MODEL = CONFIG["notes"]["model"]
DEFAULT_CHUNK_SIZE = CONFIG["notes"]["chunk_size"]
PROMPTS_DIR = PROJECT_ROOT / "prompts"


# ── 输入解析 ──────────────────────────────────────────

def read_transcript(path: Path) -> str:
    """读取转录 Markdown，剥离 frontmatter、分段标记与质检标记，返回纯文本"""
    content = path.read_text(encoding="utf-8")
    # 剥离 frontmatter
    content = re.sub(r"^---\n.*?\n---\n", "", content, flags=re.DOTALL)
    # 剥离分段标题（### [HH:MM:SS] 段 N）
    content = re.sub(r"^### \[[\d:]+\] 段 \d+\s*$", "", content, flags=re.MULTILINE)
    # 剥离质检标记（跳过段 / 幻觉过滤段的引用行）
    content = re.sub(r"^> ⏭ 跳过：.*$", "", content, flags=re.MULTILINE)
    content = re.sub(r"^> ⚠ 疑似幻觉已过滤：.*$", "", content, flags=re.MULTILINE)
    content = re.sub(r"^> 原文：.*$", "", content, flags=re.MULTILINE)
    # 压缩连续空行
    content = re.sub(r"\n{3,}", "\n\n", content).strip()
    return content


def read_slides(path: Path) -> str:
    """提取课件内容（PDF 用 pypdf；文本类直接读）"""
    if not path or not path.exists():
        return ""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            pages = []
            for i, page in enumerate(reader.pages):
                text = (page.extract_text() or "").strip()
                if text:
                    pages.append(f"【第 {i + 1} 页】\n{text}")
            return "\n\n".join(pages)
        except Exception as e:
            return f"[课件解析失败: {e}]"
    elif suffix in (".md", ".txt", ".markdown"):
        return path.read_text(encoding="utf-8", errors="replace")
    else:
        return ""


# ── Prompt 组装 ───────────────────────────────────────

def load_prompt_template(name: str) -> str:
    p = PROMPTS_DIR / name
    if p.exists():
        return p.read_text(encoding="utf-8")
    return ""


def build_summary_prompt(chunk: str, idx: int, total: int, context: str = "") -> str:
    """map 阶段：对转录片段做要点提炼"""
    return f"""你是一名课堂笔记助手。以下是一节课转录文本的第 {idx}/{total} 部分{('（上下文：' + context + '）') if context else ''}。

请提取这一部分的：
1. 核心概念与定义
2. 关键结论或公式
3. 举例与说明

要求：忠实原文，不编造；用简洁的中文条目输出；若本段内容为空泛过渡性内容，输出"（过渡内容，无核心要点）"。

=== 转录片段开始 ===
{chunk}
=== 转录片段结束 ===

请直接输出要点，不要开场白。"""


def build_final_prompt(summaries: str, slides: str, course: str, date_str: str) -> str:
    """reduce 阶段：合并要点 + 课件，生成结构化笔记"""
    slides_part = f"""
=== 课件内容 ===
{slides[:12000]}
=== 课件内容结束 ===
""" if slides.strip() else "（本次无课件）"

    return f"""你是一名严谨的课堂笔记整理助手。

课程：{course}
日期：{date_str}

【转录要点】
{summaries}

{slides_part}

请生成一份结构化课堂笔记，要求：

1. **以转录要点为主体**，课件用于补充公式/定义/结构
2. 结构建议（**根据课程类型灵活组织，不要强行套用模板**）：
   - 一句话总结（所有课程适用）
   - 核心概念（所有课程适用）
   - 重点内容（所有课程适用，分小节展开）
   - 数学公式（**仅当本课含真正的数学公式时才有此节**；语言类、文科类课程必须省略，语法规则用表格或列表表达，不要用公式框）
   - 疑点与待确认（所有课程适用）
3. 只使用 markdown 正文（可以包含小节标题、列表、表格、公式），不要输出 YAML 元数据头
4. **不要输出课程主标题**（系统已自动添加），直接从"一句话总结"等小节开始
5. 不要输出"好的""以下是"之类的开场白
6. 忠实于原始内容，不编造，不确定处标注"（待确认）"
7. 中文输出

直接开始输出 markdown 正文："""


# ── 本地 LLM 推理 ─────────────────────────────────────

class LocalLLM:
    """mlx-lm 本地推理封装"""

    def __init__(self, model_repo: str):
        from mlx_lm import load
        print(f"[LLM] 加载模型 {model_repo} ...", flush=True)
        t0 = time.time()
        self.model, self.tokenizer = load(model_repo)
        print(f"[LLM] 模型就绪（{time.time() - t0:.1f}s）", flush=True)

    def generate(self, prompt: str, max_tokens: int = 2048, temperature: float = 0.4) -> str:
        from mlx_lm import generate
        messages = [{"role": "user", "content": prompt}]
        formatted = self.tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True,
            enable_thinking=False,   # Qwen3 混合推理模式，笔记任务关闭思考提升速度
        )
        t0 = time.time()
        out = generate(
            self.model, self.tokenizer,
            prompt=formatted,
            max_tokens=max_tokens,
            verbose=False,
        )
        dt = time.time() - t0
        n_chars = len(out)
        print(f"[LLM] 生成 {n_chars} 字（{dt:.1f}s, ~{n_chars / max(dt, 0.01):.0f} 字/秒）", flush=True)
        # 剥离可能的 thinking 标签
        out = re.sub(r"</?think>", "", out).strip()
        return out


# ── 分块与主流程 ──────────────────────────────────────

def split_transcript(text: str, max_chars: int = 3500) -> list[str]:
    """按段落边界切分转录文本，避免切断句子"""
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    chunks, current, size = [], [], 0
    for p in paragraphs:
        if size + len(p) > max_chars and current:
            chunks.append("\n".join(current))
            current, size = [p], len(p)
        else:
            current.append(p)
            size += len(p)
    if current:
        chunks.append("\n".join(current))
    return chunks


def main():
    parser = argparse.ArgumentParser(description="转录+课件 → 本地生成课堂笔记")
    parser.add_argument("--transcript", required=True, help="转录 Markdown 路径")
    parser.add_argument("--slides", default="", help="课件文件路径（PDF/文本），可选")
    parser.add_argument("--course", default="", help="课程名（写入 frontmatter topic）")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="mlx-lm 模型仓库")
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE, help="转录分块字符数")
    args = parser.parse_args()

    transcript_path = Path(args.transcript).expanduser()
    if not transcript_path.is_absolute():
        transcript_path = (Path.cwd() / transcript_path).resolve()
    if not transcript_path.exists():
        print(f"❌ 转录文件不存在: {transcript_path}")
        sys.exit(1)

    slides_path = Path(args.slides).expanduser() if args.slides else None
    course = args.course or transcript_path.stem

    print(f"""
╔══════════════════════════════════════════════════╗
║  Lecture Copilot — 本地笔记生成（mlx-lm）         ║
╠══════════════════════════════════════════════════╣
║  转录: {str(transcript_path.name):<40}║
║  课件: {(slides_path.name if slides_path else '（无）'):<40}║
║  模型: {args.model:<40}║
╚══════════════════════════════════════════════════╝
""")

    # 1. 读取输入
    transcript = read_transcript(transcript_path)
    slides = read_slides(slides_path) if slides_path else ""
    print(f"转录文本 {len(transcript)} 字；课件 {'有' if slides else '无'}"
          + (f"（{len(slides)} 字）" if slides else ""))

    # 2. 加载本地模型
    llm = LocalLLM(args.model)

    # 3. Map：分块提炼要点
    chunks = split_transcript(transcript, args.chunk_size)
    print(f"\n[MAP] 转录分为 {len(chunks)} 块，逐块提炼...")
    summaries = []
    for i, chunk in enumerate(chunks, 1):
        print(f"  块 {i}/{len(chunks)}（{len(chunk)} 字）")
        summary = llm.generate(build_summary_prompt(chunk, i, len(chunks)), max_tokens=800)
        summaries.append(f"### 片段 {i}\n{summary}")
    merged = "\n\n".join(summaries)

    # 4. Reduce：合并生成笔记
    print(f"\n[REDUCE] 合并生成最终笔记 ...")
    final = llm.generate(
        build_final_prompt(merged, slides, course, datetime.now().strftime("%Y-%m-%d")),
        max_tokens=3000,
    )

    # 5. 写文件（纯 Markdown，无 YAML frontmatter）
    # 后处理：模型若把小节标题写成 H1，降级为 H2（主标题已由系统添加）
    final = re.sub(r"^# ", "## ", final, flags=re.MULTILINE)
    out_dir = transcript_path.parent
    out_path = out_dir / f"{transcript_path.stem.replace('-转录', '')}-笔记.md"
    header = f"# {course} 课堂笔记\n\n> 日期：{datetime.now().strftime('%Y-%m-%d')}"
    source_note = f" · 转录：`{transcript_path.name}`"
    if slides_path:
        source_note += f" · 课件：`{slides_path.name}`"
    out_path.write_text(header + source_note + "\n\n---\n\n" + final.strip() + "\n", encoding="utf-8")

    print(f"""
✅ 笔记已生成: {out_path}
""")


if __name__ == "__main__":
    main()
