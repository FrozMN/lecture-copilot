#!/usr/bin/env python3
"""
record_and_transcribe.py — 课堂录音 + 准实时转录

功能：
1. 从麦克风录音，同时保存为 WAV 音频文件
2. 每 N 秒（默认 45s）对增量音频分段转录（mlx-whisper large-v3-turbo）
3. 实时追加到 Markdown 转录文档
4. Ctrl+C 停止后完成最后一段转录

延迟特性：准实时，延迟 < 1 分钟（分块大小可配置）

用法：
    python scripts/record_and_transcribe.py --name "课程名-第1讲"
    python scripts/record_and_transcribe.py --name test --chunk 30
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

# 本地模块：注入静态 ffmpeg（mlx-whisper 依赖）+ 读取配置
sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_utils import ensure_ffmpeg_on_path
from config_utils import load_config, output_dir

ensure_ffmpeg_on_path()

CONFIG = load_config()

# ── 配置 ──────────────────────────────────────────────
SAMPLE_RATE = CONFIG["audio"]["sample_rate"]
CHANNELS = CONFIG["audio"]["channels"]
DEFAULT_CHUNK_SECONDS = CONFIG["transcribe"]["chunk_seconds"]
MODEL_REPO = CONFIG["transcribe"]["model"]
OUTPUT_DIR = output_dir()


class Recorder:
    """麦克风录音器：持续采集，按块输出到转录队列，同时写入 WAV 文件"""

    def __init__(self, wav_path: Path, chunk_seconds: int, transcribe_queue: queue.Queue):
        self.wav_path = wav_path
        self.chunk_frames = chunk_seconds * SAMPLE_RATE
        self.queue = transcribe_queue
        self.buffer = []                 # 当前块的音频帧
        self.buffer_len = 0
        self.stream = None
        self.wav_file = None
        self.running = False
        self.total_frames = 0
        self.start_time = None

    def _callback(self, indata, frames, time_info, status):
        if status:
            print(f"[警告] 音频流状态: {status}", file=sys.stderr)
        mono = indata[:, 0].copy()
        self.wav_file.writeframes(mono.tobytes())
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
        self.queue.put(chunk)

    def start(self):
        self.wav_file = wave.open(str(self.wav_path), "wb")
        self.wav_file.setnchannels(CHANNELS)
        self.wav_file.setsampwidth(2)  # int16
        self.wav_file.setframerate(SAMPLE_RATE)
        device = CONFIG["audio"].get("device") or None
        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            device=device,
            callback=self._callback,
        )
        self.running = True
        self.start_time = time.time()
        self.stream.start()

    def stop(self):
        self.running = False
        if self.stream:
            self.stream.stop()
            self.stream.close()
        self._flush_chunk()             # 提交最后残块
        if self.wav_file:
            self.wav_file.close()

    @property
    def elapsed(self) -> float:
        return time.time() - self.start_time if self.start_time else 0.0


class Transcriber(threading.Thread):
    """转录工作线程：从队列取音频块，mlx-whisper 转录，写 Markdown"""

    def __init__(self, queue: queue.Queue, md_path: Path, model_repo: str, language: str, initial_prompt: str):
        super().__init__(daemon=True)
        self.queue = queue
        self.md_path = md_path
        self.model_repo = model_repo
        self.language = language
        self.initial_prompt = initial_prompt
        self.stop_flag = threading.Event()
        self.segment_index = 0
        self.session_start = datetime.now()
        self._md_initialized = False

    def _init_markdown(self):
        self.md_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.md_path, "w", encoding="utf-8") as f:
            f.write(f"# 课堂转录 — {self.session_start.strftime('%Y-%m-%d %H:%M')}\n\n")
            f.write(f"> 模型：{self.model_repo} · 准实时转录（分块处理）\n")
            f.write(f"> 音频文件：`{self.md_path.stem}.wav`\n\n---\n\n")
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
                chunk = self.queue.get(timeout=0.5)
            except queue.Empty:
                continue
            self.segment_index += 1
            audio = chunk.astype(np.float32) / 32768.0
            t0 = time.time()
            try:
                result = mlx_whisper.transcribe(
                    audio,
                    path_or_hf_repo=self.model_repo,
                    language=self.language,
                    initial_prompt=self.initial_prompt or None,
                )
                text = result.get("text", "").strip()
            except Exception as e:
                text = f"[转录错误: {e}]"
            dt = time.time() - t0
            ts = datetime.now().strftime("%H:%M:%S")
            print(f"[{ts}] 第{self.segment_index}段 ({dt:.1f}s): {text[:80]}{'...' if len(text) > 80 else ''}", flush=True)
            # 追写 Markdown
            with open(self.md_path, "a", encoding="utf-8") as f:
                f.write(f"### [{ts}] 段 {self.segment_index}\n\n{text}\n\n")


def main():
    parser = argparse.ArgumentParser(description="课堂录音 + 准实时转录")
    parser.add_argument("--name", required=True, help="会话名称（用于输出文件名）")
    parser.add_argument("--chunk", type=int, default=DEFAULT_CHUNK_SECONDS, help=f"分块秒数（默认 {DEFAULT_CHUNK_SECONDS}）")
    parser.add_argument("--language", default=CONFIG["transcribe"]["language"], help="语言代码（zh / en / auto）")
    parser.add_argument("--model", default=MODEL_REPO, help="mlx-whisper 模型仓库")
    parser.add_argument("--prompt", default=CONFIG["transcribe"].get("initial_prompt", ""), help="初始提示词（注入专业术语提升识别率）")
    args = parser.parse_args()

    session_dir = OUTPUT_DIR / args.name
    session_dir.mkdir(parents=True, exist_ok=True)
    wav_path = session_dir / f"{args.name}.wav"
    md_path = session_dir / f"{args.name}-转录.md"

    print(f"""
╔══════════════════════════════════════════════════╗
║  Lecture Copilot — 录音 + 准实时转录             ║
╠══════════════════════════════════════════════════╣
║  会话名称: {args.name:<38}║
║  分块时长: {args.chunk} 秒（延迟上限约 {args.chunk}s）{'':<15}║
║  模型: {args.model:<41}║
║  音频输出: output/{args.name}/{args.name}.wav{'':<10}║
║  转录输出: output/{args.name}/{args.name}-转录.md{'':<7}║
╚══════════════════════════════════════════════════╝

按 Ctrl+C 结束录音（最后一段会自动转录）
""")

    q = queue.Queue()
    recorder = Recorder(wav_path, args.chunk, q)
    transcriber = Transcriber(q, md_path, args.model, args.language, args.prompt)

    transcriber.start()
    time.sleep(1)   # 给模型加载一点时间
    recorder.start()

    try:
        while True:
            time.sleep(2)
            mins, secs = divmod(int(recorder.elapsed), 60)
            print(f"\r⏺  录音中... {mins:02d}:{secs:02d}（队列中 {q.qsize()} 块）", end="", flush=True)
    except KeyboardInterrupt:
        print("\n\n⏹  停止录音，等待最后转录完成...")
        recorder.stop()
        transcriber.stop_flag.set()
        transcriber.join(timeout=300)

    print(f"""
✅ 完成
   音频: {wav_path}
   转录: {md_path}
""")


if __name__ == "__main__":
    main()
