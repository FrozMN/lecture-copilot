#!/usr/bin/env python3
"""
record_and_transcribe.py — 课堂录音 + 准实时转录

功能：
1. 从麦克风录音，同时保存为 WAV 音频文件
2. 每 N 秒（默认 45s）对增量音频分段转录（mlx-whisper large-v3-turbo）
3. 实时追加到 Markdown 转录文档
4. Ctrl+C 停止后完成最后一段转录

延迟特性：准实时，延迟 < 1 分钟（分块大小可配置）

设备：默认读取 config.yaml 的 audio.device（留空=系统默认），
      也可用 --device 临时指定设备名或 device_presets 中的键（builtin / wireless）。

用法：
    python scripts/record_and_transcribe.py --name "课程名-第1讲"
    python scripts/record_and_transcribe.py --name test --chunk 30
    python scripts/record_and_transcribe.py --name "课程" --device wireless
"""

import argparse
import queue
import sys
import threading
import time
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
import sounddevice as sd

# 本地模块：注入静态 ffmpeg（mlx-whisper 依赖）+ 读取配置 + 质检
sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_utils import ensure_ffmpeg_on_path
from config_utils import load_config, output_dir, resolve_device
from quality import check_audio, filter_hallucination_text

ensure_ffmpeg_on_path()

CONFIG = load_config()

# ── 配置 ──────────────────────────────────────────────
SAMPLE_RATE = CONFIG["audio"]["sample_rate"]
CHANNELS = CONFIG["audio"]["channels"]
DEFAULT_CHUNK_SECONDS = CONFIG["transcribe"]["chunk_seconds"]
MODEL_REPO = CONFIG["transcribe"]["model"]
OUTPUT_DIR = output_dir()


def _fmt_sec(s: float) -> str:
    """秒 → HH:MM:SS"""
    m, sec = divmod(int(s), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}"


class Recorder:
    """单轨录音器：持续采集一个设备，按块输出到转录队列，同时写入 WAV 文件

    多轨模式下每个轨道一个实例（如：麦克风轨 + BlackHole 系统音频轨），
    队列消息格式为 (track_label, chunk)。
    """

    def __init__(self, wav_path: Path, chunk_seconds: int, transcribe_queue: queue.Queue,
                 device=None, track_label: str = ""):
        self.wav_path = wav_path
        self.chunk_frames = chunk_seconds * SAMPLE_RATE
        self.queue = transcribe_queue
        self.device = device           # None = 系统默认输入设备
        self.track_label = track_label # 轨道标签（多轨时用于标注）
        self.buffer = []                 # 当前块的音频帧
        self.buffer_len = 0
        self.stream = None
        self.wav_file = None
        self.running = False
        self.total_frames = 0
        self.start_time = None
        self.last_callback = time.time()  # 最近一次音频回调时间（看门狗用）
        self.stalled = False              # 是否已因回调静默触发流重建

    def _callback(self, indata, frames, time_info, status):
        if not self.running:
            return                        # 停止流程中忽略迟到的回调
        if status:
            print(f"[警告] {self.track_label or '音频'}流状态: {status}", file=sys.stderr, flush=True)
        self.last_callback = time.time()
        mono = indata[:, 0].copy()
        try:
            self.wav_file.writeframes(mono.tobytes())
        except Exception:
            return                        # WAV 可能已在停止流程中关闭，静默丢弃
        self.total_frames += frames
        # 累积到当前块
        self.buffer.append(mono)
        self.buffer_len += frames
        # 块满则提交转录
        if self.buffer_len >= self.chunk_frames:
            self._flush_chunk()

    def _flush_chunk(self):
        if not self.buffer:
            return
        chunk = np.concatenate(self.buffer)
        self.buffer = []
        self.buffer_len = 0
        # 块的音频起始位置（秒）
        offset = max(0.0, (self.total_frames - len(chunk)) / SAMPLE_RATE)
        self.queue.put((self.track_label, chunk, offset))

    def _open_stream(self):
        device = self.device if self.device is not None else (CONFIG["audio"].get("device") or None)
        stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            device=device,
            callback=self._callback,
        )
        stream.start()
        return stream

    def start(self):
        self.wav_file = wave.open(str(self.wav_path), "wb")
        self.wav_file.setnchannels(CHANNELS)
        self.wav_file.setsampwidth(2)  # int16
        self.wav_file.setframerate(SAMPLE_RATE)
        self.running = True
        self.start_time = time.time()
        self.last_callback = time.time()
        self.stream = self._open_stream()

    def rebuild_stream(self):
        """音频回调静默时重建输入流（麦克风流中断的兜底恢复，2026-10-28/11-12 事件）"""
        print(f"[看门狗] {self.track_label or '音频'}流无回调，重建输入流...",
              file=sys.stderr, flush=True)
        try:
            if self.stream:
                try:
                    self.stream.stop()
                    self.stream.close()
                except Exception:
                    pass
            self.stream = self._open_stream()
            self.last_callback = time.time()
            print(f"[看门狗] {self.track_label or '音频'}流已重建", file=sys.stderr, flush=True)
        except Exception as e:
            print(f"[看门狗] 音频流重建失败: {e}", file=sys.stderr, flush=True)

    def stop(self, timeout: float = 10.0):
        """停止录音：先提交残块/关闭 WAV，再关闭音频流（关闭操作带超时保护）

        顺序很重要：音频流异常时 stream.stop() 可能永久阻塞（实测事件），
        因此先落盘再关流，且关流放在守护线程里并限制等待时间。
        """
        self.running = False
        self._flush_chunk()             # 提交最后残块（不依赖音频流状态）
        if self.wav_file:
            try:
                self.wav_file.close()
            except Exception as e:
                print(f"[警告] WAV 关闭异常: {e}", file=sys.stderr, flush=True)
            self.wav_file = None
        stream, self.stream = self.stream, None
        if stream:
            closer = threading.Thread(target=self._close_stream_safe, args=(stream,), daemon=True)
            closer.start()
            closer.join(timeout)
            if closer.is_alive():
                print(f"[警告] 音频流关闭超时（>{timeout:.0f}s），已跳过继续",
                      file=sys.stderr, flush=True)

    def _close_stream_safe(self, stream):
        try:
            stream.stop()
            stream.close()
        except Exception as e:
            print(f"[警告] 音频流关闭异常: {e}", file=sys.stderr, flush=True)

    @property
    def elapsed(self) -> float:
        return time.time() - self.start_time if self.start_time else 0.0


class Transcriber(threading.Thread):
    """转录工作线程：从队列取音频块，先质检再转录，写 Markdown

    防幻觉四层防御：
      1/2. 音频预检（静音 RMS + 稳态噪声 CV）— 见 quality.check_audio
      3.   Whisper 参数（condition_on_previous_text=False 等）
      4.   文本后处理（幻觉短语 + 重复模式）— 见 quality.is_likely_hallucination
    """

    def __init__(self, queue: queue.Queue, md_path: Path, model_repo: str, language: str,
                 initial_prompt: str, quality_cfg: dict | None = None, multi_track: bool = False):
        super().__init__(daemon=True)
        self.queue = queue
        self.md_path = md_path
        self.model_repo = model_repo
        self.language = language
        self.initial_prompt = initial_prompt
        self.quality_cfg = quality_cfg or {}
        self.multi_track = multi_track   # 多轨模式：段标记带轨道标签
        self.stop_flag = threading.Event()
        self.segment_index = 0
        self.session_start = datetime.now()
        self._md_initialized = False
        self.skipped = 0          # 预检跳过的段数
        self.filtered = 0         # 幻觉过滤的段数

    def _init_markdown(self):
        self.md_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.md_path, "w", encoding="utf-8") as f:
            f.write(f"# 课堂转录 — {self.session_start.strftime('%Y-%m-%d %H:%M')}\n\n")
            f.write(f"> 模型：{self.model_repo} · 准实时转录（分块处理）\n")
            if self.multi_track:
                f.write(f"> 多轨录制：每段带 [轨道] 标注（如 [现场] / [旁白]）\n")
            else:
                f.write(f"> 音频文件：`{self.md_path.stem}.wav`\n")
            f.write("\n---\n\n")
        self._md_initialized = True

    def run(self):
        import mlx_whisper  # 延迟导入（首次加载模型）
        print("[转录线程] 加载模型...", flush=True)
        # 预加载模型（第一次调用时缓存）
        mlx_whisper.transcribe(
            np.zeros(SAMPLE_RATE, dtype=np.float32),
            path_or_hf_repo=self.model_repo,
            language=self.language,
        )
        print("[转录线程] 模型就绪", flush=True)
        self._init_markdown()

        while not (self.stop_flag.is_set() and self.queue.empty()):
            try:
                msg = self.queue.get(timeout=0.5)
            except queue.Empty:
                continue
            # 队列消息：(track_label, chunk[, offset_sec])；兼容旧格式
            offset = None
            if isinstance(msg, tuple):
                if len(msg) == 3:
                    track_label, chunk, offset = msg
                else:
                    track_label, chunk = msg
            else:
                track_label, chunk = "", msg
            self.segment_index += 1
            audio = chunk.astype(np.float32) / 32768.0
            ts = datetime.now().strftime("%H:%M:%S")
            seg_tag = f" [{track_label}]" if (self.multi_track and track_label) else ""
            # 音频位置标记（块起始时间）
            if offset is not None:
                chunk_sec = self.quality_cfg.get("chunk_seconds", 45)
                seg_tag = f" [音频 {_fmt_sec(offset)}-{_fmt_sec(offset + chunk_sec)}]" + seg_tag

            # ── 层 1/2：音频预检（静音 / 稳态噪声）──
            skip, reason = check_audio(
                audio,
                sr=SAMPLE_RATE,
                rms_threshold=self.quality_cfg.get("silence_rms_threshold", 0.0005),
                cv_threshold=self.quality_cfg.get("flat_noise_cv_threshold", 0.1),
                cv_min_rms=self.quality_cfg.get("cv_min_rms", 0.0005),
            )
            if skip:
                self.skipped += 1
                print(f"[{ts}] 第{self.segment_index}段{seg_tag} ⏭ 跳过（{reason}）", flush=True)
                with open(self.md_path, "a", encoding="utf-8") as f:
                    f.write(f"### [{ts}] 段 {self.segment_index}{seg_tag}\n\n"
                            f"> ⏭ 跳过：{reason}\n\n")
                continue

            # ── 层 3：转录（含防幻觉参数）──
            t0 = time.time()
            try:
                result = mlx_whisper.transcribe(
                    audio,
                    path_or_hf_repo=self.model_repo,
                    language=self.language,
                    initial_prompt=self.initial_prompt or None,
                    # 防幻觉参数：不依赖前文（避免跨段传播）、跳过长静音间隙、
                    # 提高无语音阈值、启用重复度检测
                    condition_on_previous_text=False,
                    hallucination_silence_threshold=self.quality_cfg.get("hallucination_silence_threshold") or None,
                    no_speech_threshold=self.quality_cfg.get("no_speech_threshold", 0.7),
                    compression_ratio_threshold=2.4,
                    logprob_threshold=-1.0,
                )
                text = result.get("text", "").strip()
            except Exception as e:
                text = f"[转录错误: {e}]"
            dt = time.time() - t0

            # ── 层 4：文本幻觉过滤（带清洗）──
            if self.quality_cfg.get("hallucination_filter", True) and not text.startswith("[转录错误"):
                bad, why, cleaned = filter_hallucination_text(text)
                if bad:
                    self.filtered += 1
                    print(f"[{ts}] 第{self.segment_index}段{seg_tag} ⚠ 疑似幻觉已过滤（{why}）", flush=True)
                    with open(self.md_path, "a", encoding="utf-8") as f:
                        f.write(f"### [{ts}] 段 {self.segment_index}{seg_tag}\n\n"
                                f"> ⚠ 疑似幻觉已过滤：{why}\n> 原文：{text[:100]}\n\n")
                    continue
                text = cleaned   # 混合型：使用清洗后的文本

            print(f"[{ts}] 第{self.segment_index}段{seg_tag} ({dt:.1f}s): {text[:80]}{'...' if len(text) > 80 else ''}", flush=True)
            # 追写 Markdown
            with open(self.md_path, "a", encoding="utf-8") as f:
                f.write(f"### [{ts}] 段 {self.segment_index}{seg_tag}\n\n{text}\n\n")


def main():
    parser = argparse.ArgumentParser(description="课堂录音 + 准实时转录")
    parser.add_argument("--name", required=True, help="会话名称（用于输出文件名）")
    parser.add_argument("--chunk", type=int, default=DEFAULT_CHUNK_SECONDS, help=f"分块秒数（默认 {DEFAULT_CHUNK_SECONDS}）")
    parser.add_argument("--language", default=CONFIG["transcribe"]["language"], help="语言代码（zh / en / auto）")
    parser.add_argument("--model", default=MODEL_REPO, help="mlx-whisper 模型仓库")
    parser.add_argument("--prompt", default=CONFIG["transcribe"].get("initial_prompt", ""), help="初始提示词（注入专业术语提升识别率）")
    parser.add_argument("--no-hallucination-filter", action="store_true",
                        help="禁用幻觉文本过滤（默认启用）")
    parser.add_argument("--device", default=None,
                        help="录音设备名，或 config.yaml 中 audio.device_presets 的键"
                             "（如 builtin / wireless）；默认读取 config.audio.device，空=系统默认")
    parser.add_argument("--system-audio", metavar="DEVICE", nargs="?", const="__auto__",
                        help="启用双轨录制：第二轨采集系统音频"
                             "（默认使用 config.audio.device_presets.system_audio）")
    parser.add_argument("--duration", type=int, default=0,
                        help="录制时长（秒），到达后自动停止；0 = 手动 Ctrl+C 停止")
    args = parser.parse_args()

    # 设备名解析：命令行 > config.audio.device > 系统默认
    if args.system_audio == "__auto__":
        args.system_audio = resolve_device("system_audio")
        if not args.system_audio:
            parser.error("未配置 audio.device_presets.system_audio；"
                         "请在 config.yaml 中配置，或用 --system-audio 设备名 显式指定")

    session_dir = OUTPUT_DIR / args.name
    session_dir.mkdir(parents=True, exist_ok=True)
    md_path = session_dir / f"{args.name}-转录.md"

    # ── 轨道解析（单轨/双轨）──
    tracks: list[tuple[str, object]] = []   # [(label, device)]
    if args.system_audio:
        # 双轨：麦克风（现场）+ 系统音频（旁白）
        mic_setting = args.device if args.device is not None else CONFIG["audio"].get("device")
        mic_device = resolve_device(mic_setting)
        tracks = [
            ("现场", mic_device),
            ("旁白", resolve_device(args.system_audio)),
        ]
    else:
        # 单轨（兼容旧行为，多轨配置也支持）
        cfg_tracks = CONFIG["audio"].get("tracks")
        if cfg_tracks:
            tracks = [(t.get("label", ""), resolve_device(t.get("device"))) for t in cfg_tracks]
        else:
            mic_setting = args.device if args.device is not None else CONFIG["audio"].get("device")
            tracks = [("", resolve_device(mic_setting))]

    multi_track = len(tracks) > 1

    # ── 输出路径 ──
    if multi_track:
        wav_paths = [(label, session_dir / f"{args.name}-{label}.wav") for label, _ in tracks]
    else:
        wav_paths = [(tracks[0][0], session_dir / f"{args.name}.wav")]

    track_desc = " + ".join(f"{lbl or '默认'}({dev or '默认设备'})" for lbl, dev in tracks)
    print(f"""
╔══════════════════════════════════════════════════╗
║  Lecture Copilot — 录音 + 准实时转录             ║
╠══════════════════════════════════════════════════╣
║  会话名称: {args.name:<38}║
║  分块时长: {args.chunk} 秒（延迟上限约 {args.chunk}s）{'':<15}║
║  模型: {args.model:<41}║
║  轨道: {track_desc[:40]:<41}║
║  转录输出: output/{args.name}/{args.name}-转录.md{'':<7}║
╚══════════════════════════════════════════════════╝

按 Ctrl+C 结束录音（最后一段会自动转录）
""")

    q = queue.Queue()
    recorders = [
        Recorder(wav_path, args.chunk, q, device=device, track_label=label)
        for (label, device), (_, wav_path) in zip(tracks, wav_paths)
    ]
    quality_cfg = dict(CONFIG["transcribe"])
    quality_cfg["chunk_seconds"] = args.chunk   # 同步命令行分块参数（用于音频位置标记）
    if args.no_hallucination_filter:
        quality_cfg["hallucination_filter"] = False
    transcriber = Transcriber(q, md_path, args.model, args.language, args.prompt,
                              quality_cfg, multi_track=multi_track)

    transcriber.start()
    time.sleep(1)   # 给模型加载一点时间
    for r in recorders:
        r.start()

    try:
        while True:
            time.sleep(2)
            elapsed = recorders[0].elapsed
            mins, secs = divmod(int(elapsed), 60)
            limit = f"/{args.duration // 60}:{args.duration % 60:02d}" if args.duration else ""
            print(f"\r⏺  录音中... {mins:02d}:{secs:02d}{limit}（{len(recorders)} 轨，队列中 {q.qsize()} 块）", end="", flush=True)

            # 回调静默看门狗：麦克风流中断时自动重建（2026-10-28 / 2026-11-12 事件）
            for r in recorders:
                if not r.running:
                    continue
                silent = time.time() - r.last_callback
                if silent > 10:
                    if not r.stalled:
                        r.stalled = True
                        print(f"\n[看门狗] {r.track_label or '音频'}流已 {silent:.0f}s 无回调，尝试重建...",
                              file=sys.stderr, flush=True)
                        r.rebuild_stream()
                elif silent < 5:
                    r.stalled = False

            if args.duration > 0 and elapsed >= args.duration:
                print(f"\n\n⏹  到达设定时长 {args.duration}s，自动停止...", flush=True)
                break
    except KeyboardInterrupt:
        print("\n\n⏹  手动停止录音，等待最后转录完成...", flush=True)

    for r in recorders:
        r.stop()
    transcriber.stop_flag.set()
    transcriber.join(timeout=300)
    if transcriber.is_alive() or not q.empty():
        print("\n⚠ 转录线程未在 300s 内完成全部音频块；WAV 已完整保存，"
              "可运行 transcribe_file.py 补转缺失片段。", file=sys.stderr, flush=True)

    wav_out = "\n   ".join(str(p) for _, p in wav_paths)
    print(f"""
✅ 完成
   音频: {wav_out}
   转录: {md_path}
   统计: {transcriber.segment_index} 个音频段中，跳过 {transcriber.skipped} 个（静音/噪声），过滤 {transcriber.filtered} 个（幻觉文本）
""", flush=True)


if __name__ == "__main__":
    main()
