#!/usr/bin/env python3
"""
quality.py — 音频质量检测与转录幻觉过滤

问题背景：
    Whisper 对静音/噪声输入会产生 "幻觉"（hallucination）——输出训练数据中的
    高频短语（如 "请点赞订阅转发"、"感谢观看"、"Thanks for watching" 等）。
    实测发现这类幻觉输出的 no_speech_prob 可能极低（模型自认为有语音），
    因此不能只依赖 Whisper 内置阈值，需要多层防御。

四层防御体系：
    1. 音频 RMS 预检     → 拦截纯静音与低电平底噪
    2. 稳态噪声检测（CV） → 拦截白噪声/风扇声等能量高但无语音起伏的输入
    3. Whisper 参数      → 减少幻觉生成与跨段传播（在调用方设置）
    4. 文本后处理        → 拦截漏网的幻觉文本（短语黑名单 + 重复模式）
"""

import re

import numpy as np

# ── 第 1、2 层：音频检测 ───────────────────────────────

def audio_rms(audio: np.ndarray) -> float:
    """音频的均方根能量（float32 [-1,1] 输入）"""
    if len(audio) == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))


def energy_cv(audio: np.ndarray, sr: int = 16000, win_ms: int = 100) -> float:
    """
    短时能量变异系数（std/mean）。

    语音有音节起伏（实测 CV ≈ 0.4+），稳态噪声能量均匀（CV ≈ 0.02），
    因此该指标可有效区分"有语音起伏"与"持续稳态噪声"。

    返回：CV 值；对过短或全零音频返回 0.0
    """
    win = max(1, int(win_ms * sr / 1000))
    n = len(audio) // win * win
    if n == 0:
        return 0.0
    frames = audio[:n].reshape(-1, win)
    energies = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1) + 1e-12)
    mean = float(energies.mean())
    if mean < 1e-9:
        return 0.0
    return float(energies.std() / mean)


def check_audio(audio: np.ndarray, sr: int = 16000,
                rms_threshold: float = 0.0005,
                cv_threshold: float = 0.1,
                cv_min_rms: float = 0.0005) -> tuple[bool, str]:
    """
    音频预检：判断该段是否应跳过转录。

    返回 (是否跳过, 原因)

    规则（基于真实课堂录音标定，2026-09-22）：
      1. RMS < rms_threshold                    → 静音，跳过
         实测参考：数字静音 0.0000，课堂远场语音最低 0.0014
      2. RMS >= cv_min_rms 且 CV < cv_threshold → 稳态噪声，跳过
         实测参考：稳态噪声 CV≈0.017，真实课堂语音 CV≥0.14
    """
    if len(audio) == 0:
        return True, "空音频"

    rms = audio_rms(audio)
    if rms_threshold > 0 and rms < rms_threshold:
        return True, f"静音（RMS {rms:.5f} < {rms_threshold}）"

    if cv_threshold > 0 and rms >= cv_min_rms:
        cv = energy_cv(audio, sr)
        if cv < cv_threshold:
            return True, f"稳态噪声（能量CV {cv:.3f} < {cv_threshold}）"

    return False, ""


# ── 第 4 层：幻觉文本过滤 ──────────────────────────────

# Whisper 幻觉短语（分词表）
# 强特征短语：长且特异，几乎不可能出现在真实课堂内容中 → 任何位置都清洗
STRONG_HALLUCINATION_PHRASES = [
    # 中文 — 视频平台字幕尾注（长短语）
    "请不吝点赞", "不吝点赞", "点赞订阅", "订阅转发", "请订阅", "订阅频道",
    "打赏支持", "明镜与点点", "明镜", "点点栏目",
    "感谢观看", "感谢收看", "谢谢观看", "谢谢收看", "谢谢大家观看", "感谢大家观看",
    "字幕由", "字幕组", "字幕志愿者", "字幕提供", "中文字幕", "字幕制作",
    "一键三连", "观众老爷", "小铃铛",
    # 英文 — YouTube 字幕尾注
    "thank you for watching", "thanks for watching", "please subscribe",
    "subscribe to my channel", "like and subscribe", "subtitles by",
    "subtitle by", "amara.org", "watch more videos",
]

# 弱特征词：短且通用，可能出现在真实内容中（如“点赞”出现在新媒体课）→ 仅高覆盖率时清洗
WEAK_HALLUCINATION_PHRASES = [
    "点赞", "转发", "关注我",
]

# 兼容旧接口：判定用全表
HALLUCINATION_PHRASES = STRONG_HALLUCINATION_PHRASES + WEAK_HALLUCINATION_PHRASES

# 幻觉碎片词（清洗阶段使用，更激进：用于移除短语残留）
HALLUCINATION_FRAGMENTS = [
    "订阅", "转发", "打赏", "点赞", "栏目", "字幕", "观看",
    "谢谢大家", "谢谢", "感谢",
]

# 非目标语言片段（中文课程幻觉特征）：
#   西里尔/谚文：连续 2+ 字符（中文课不会出现俄语/韩语）
#   日语假名：连续 2+ 字符（保护单字“の”等中文网络用法）
#   希伯来/阿拉伯/天城文/泰文等：连续 2+ 字符（中文课的幻觉文字系统）
#   保留：拉丁字母（英文术语）、希腊字母（数学符号）
_NON_TARGET_LANG_RE = re.compile(
    r"[\u0400-\u04FF\uAC00-\uD7AF]{2,}"
    r"|[\u3040-\u30FF]{2,}"
    r"|[\u0590-\u05FF\u0600-\u06FF\u0900-\u097F\u0E00-\u0E7F]{2,}"
)

# 标点与空白（用于归一化比较）
_PUNCT_RE = re.compile(r"[\s，。！？、；：,.!?;:\"'“”‘’（）()\[\]【】<>《》—-]+")
# 连续重复模式：同一 2-20 字符片段重复 3 次以上
# （上限 20 可捕获“我怨你一ctions”等中英混合长单元重复）
_REPEAT_RE = re.compile(r"(.{2,20}?)\1{2,}")
# 幻觉短语覆盖率阈值：短语占文本比例超过此值判定为幻觉
_COVERAGE_THRESHOLD = 0.6


def _normalize(text: str) -> str:
    """去标点空白 + 转小写（用于中英文统一比较）"""
    return _PUNCT_RE.sub("", text).lower()


def _hallucination_coverage(clean: str) -> tuple[float, str]:
    """
    计算黑名单短语对文本的覆盖率（防重叠）。

    返回 (覆盖率, 命中的最长短语)

    示例：
      '请不吝点赞订阅转发打赏支持明镜与点点栏目' → 高覆盖（多个短语拼成）
      '这节课讨论新媒体运营中的点赞与订阅机制' → 低覆盖（仅零星词命中）
    """
    if not clean:
        return 0.0, ""
    remaining = clean
    covered = 0
    longest_hit = ""
    # 长短语优先匹配，避免短词抢占
    for phrase in sorted(HALLUCINATION_PHRASES, key=len, reverse=True):
        p = _normalize(phrase)
        if not p:
            continue
        count = remaining.count(p)
        if count > 0:
            covered += len(p) * count
            if len(p) > len(longest_hit):
                longest_hit = phrase
            # 用占位符替换，防止后续短词重复计数
            remaining = remaining.replace(p, "\x00" * len(p))
    return covered / len(clean), longest_hit


def clean_repetitions(text: str) -> str:
    """清洗连续重复片段（保留一份）：'你心对心的你心对心的你心对心的' → '你心对心的'"""
    return _REPEAT_RE.sub(r"\1", text)


def _clean_non_target_lang(text: str) -> str:
    """移除非目标语言片段（俄语/韩语/日语假名——中文课程中的多语言幻觉特征）

    仅移除连续的非目标语言字符；若无变动则原样返回（避免标点整理导致误判）。
    """
    cleaned = _NON_TARGET_LANG_RE.sub("", text)
    if cleaned == text:
        return text
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ，,。、")
    return cleaned


def _clean_strong_phrases(text: str) -> str:
    """移除强特征幻觉短语（任何文本中都安全，几乎零误伤）

    若无任何短语被移除，原样返回（避免标点整理导致误判“已清洗”）。
    """
    cleaned = text
    for phrase in sorted(STRONG_HALLUCINATION_PHRASES, key=len, reverse=True):
        cleaned = re.sub(re.escape(phrase), "", cleaned, flags=re.IGNORECASE)
    if cleaned == text:
        return text
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ，,。、")
    return cleaned


def _weak_word_hits(text: str) -> int:
    """统计文本中出现的弱特征词种类数（用于组合检测）

    真实课堂不会同时出现多种视频平台尾注词；≥3 种同时出现即为幻觉强信号。
    """
    clean = _normalize(text)
    words = set(WEAK_HALLUCINATION_PHRASES + HALLUCINATION_FRAGMENTS)
    return sum(1 for w in words if _normalize(w) in clean)


def _clean_phrases(text: str) -> str:
    """从文本中移除幻觉短语与碎片词（保留其余内容，用于局部密集幻觉的抢救）"""
    cleaned = text
    for phrase in sorted(HALLUCINATION_PHRASES, key=len, reverse=True):
        cleaned = re.sub(re.escape(phrase), "", cleaned, flags=re.IGNORECASE)
    for frag in HALLUCINATION_FRAGMENTS:
        cleaned = re.sub(re.escape(frag), "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ，,。、")
    return cleaned


def filter_hallucination_text(text: str) -> tuple[bool, str, str]:
    """
    文本后处理（**叠加式清洗**）：所有清洗步骤依次执行，不互斥。

    返回 (是否丢弃, 原因, 处理后文本)

    流程：
      0. 预清洗：强特征短语 + 非目标语言片段（任何位置都移除）
      1. 覆盖率 ≥ 60% → 丢弃（纯幻觉）
      2. 弱词清洗：覆盖率 ≥ 25% 或弱词组合 ≥ 3 种（叠加，不返回）
      3. 重复清洗：循环处理多段连续重复（叠加）
      4. 整段单调重复（单字占比 ≥ 80%）→ 丢弃
      5. 清洗后内容 < 20 字 → 丢弃
    """
    if text is None:
        return True, "空输出", ""

    original_clean = _normalize(text)
    if not original_clean:
        return True, "空输出", ""

    notes = []

    # 0) 预清洗：强特征短语 + 非目标语言片段
    after_strong = _clean_strong_phrases(text)
    if after_strong != text:
        notes.append("幻觉短语")
        text = after_strong
    after_lang = _clean_non_target_lang(text)
    if after_lang != text:
        notes.append("非目标语言")
        text = after_lang
    clean = _normalize(text)
    if not clean:
        return True, "清洗后为空（纯幻觉短语/乱码）", ""

    # 1) 幻觉短语覆盖率（高温盖 = 纯幻觉）
    coverage, hit = _hallucination_coverage(clean)
    if coverage >= _COVERAGE_THRESHOLD:
        return True, f"幻觉短语覆盖 {coverage:.0%}（「{hit}」等）", ""

    # 2) 弱词清洗（叠加：不直接返回，继续后续清洗）
    weak_hits = _weak_word_hits(text)
    if coverage >= 0.25 or weak_hits >= 3:
        trigger = f"覆盖率 {coverage:.0%}" if coverage >= 0.25 else f"弱词组合 {weak_hits} 种"
        text = _clean_phrases(text)
        notes.append(trigger)
        clean = _normalize(text)

    # 3) 重复清洗（循环处理多段重复，叠加）
    m = _REPEAT_RE.search(clean)
    if m:
        times_total = 0
        for _ in range(8):
            mm = _REPEAT_RE.search(_normalize(text))
            if not mm:
                break
            times_total += len(mm.group(0)) // len(mm.group(1))
            text = clean_repetitions(text).strip()
        notes.append(f"重复片段×{times_total}")
        clean = _normalize(text)

    # 4) 整段单调重复（如 "哈哈哈哈哈"、"嗯嗯嗯嗯"）
    if len(clean) >= 4:
        from collections import Counter
        top_count = Counter(clean).most_common(1)[0][1]
        if top_count / len(clean) >= 0.8:
            return True, "整段单调重复", ""

    # 5) 内容充足性检查
    if len(clean) < 20:
        return True, f"清洗后内容不足（{len(clean)} 字）", ""

    # 通过：若有清洗动作则标注
    if notes:
        return False, "", f"{text}［已清洗：{'、'.join(notes)}］"
    return False, "", text


def is_likely_hallucination(text: str) -> tuple[bool, str]:
    """
    文本后处理（兼容接口）：判断转录文本是否为幻觉。

    返回 (是否幻觉, 原因)
    注："重复模式"若清洗后可保留，这里会返回 (False, "")——实际文本由
        filter_hallucination_text() 给出（带［已清洗］标注）。
    """
    bad, reason, _ = filter_hallucination_text(text)
    return bad, reason
