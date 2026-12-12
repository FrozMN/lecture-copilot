# Lecture Copilot

[English](README.md) | [简体中文](README.zh.md)

A fully **local** lecture recording, transcription and note-generation toolkit built on **mlx-whisper (large-v3-turbo)** and **mlx-lm (Qwen3)**.

> 🔒 **Privacy first** — recording, transcription and note generation all run on your Mac. No cloud APIs, no audio or text leaves the machine.
> 🍎 **Optimized for Apple Silicon** — native acceleration through the MLX framework.

---

## Features

### 🎙️ Recording + near-real-time transcription

- Records from a microphone and saves the WAV audio alongside the transcript
- Incremental transcription (45 s chunks by default, configurable); latency stays under one chunk
- Appends to Markdown in real time
- **Multi-layer anti-hallucination defence**: silent/noise-only chunks are skipped, hallucinated text is filtered, and language purity is enforced
- **Optional dual-track recording**: separate "room" audio from system audio (video/slides), labelled `[现场]` / `[旁白]` in the transcript
- **Device names live in `config.yaml`** — no hard-coded hardware names in the code; presets such as `builtin` / `wireless` can be selected with `--device`

### 🧹 Transcript post-processing

- `clean_transcript.py` — produces a cleaned transcript (`-转录-清洗版.md`): removes real-time cleaning markers, runs the additive cleaning pipeline again, and fixes the tail segment's audio range
- `enhance_audio.py` — light enhancement for low-level recordings (high-pass + RMS normalization, no noise reduction)
- `postprocess_transcribe.py` — enhances the recording and re-transcribes it, producing `-转录-增强版.md`
- `transcribe_file.py` — batch transcription for audio/video files, including OBS multi-track recordings, with optional silence-based segmentation

### 📝 Notes from transcript + slides

- Reads the transcript and course materials (PDF / text / Markdown)
- Local Qwen3 map-reduce summarization
- Outputs plain Markdown, ready to paste into any note app

---

## Requirements

- macOS 13.5+ on Apple Silicon (M1 or newer)
- Python 3.10+
- RAM: ~2 GB for transcription; 16 GB recommended when running transcription + note generation
- Disk: ~6 GB for model cache

## Installation

```bash
git clone https://github.com/FrozMN/lecture-copilot.git
cd lecture-copilot

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

> If HuggingFace is slow or blocked, use a mirror:
> ```bash
> export HF_ENDPOINT=https://hf-mirror.com
> ```

Download the models once:

```bash
.venv/bin/python -c "
from huggingface_hub import snapshot_download
snapshot_download('mlx-community/whisper-large-v3-turbo')   # ~1.5 GB
snapshot_download('mlx-community/Qwen3-8B-4bit')            # ~4.5 GB
"
```

Run the environment self-check:

```bash
.venv/bin/python scripts/setup_check.py
```

---

## Quick start (recommended)

`run.sh` reads `config.yaml`, sets the microphone input volume, then starts recording + transcription:

```bash
./run.sh --name "Course-Lecture1" --chunk 480 --duration 2400
```

- `--chunk 480` — 8-minute chunks (better context than 45 s; recommended for recorded lectures)
- `--duration 2400` — stop automatically after 40 minutes
- `--device builtin` / `--device wireless` — pick a device preset from `config.yaml`
- `Ctrl+C` stops early; the final chunk is transcribed automatically

### Manual steps

```bash
# Record + transcribe
.venv/bin/python scripts/record_and_transcribe.py --name "Course-Lecture1"

# Generate notes (after the lecture)
.venv/bin/python scripts/generate_notes.py \
    --transcript "output/Course-Lecture1/Course-Lecture1-转录.md" \
    --slides "~/slides/lecture1.pdf" \
    --course "Course"
```

### Clean / enhance / re-transcribe

```bash
# Cleaned version of the real-time transcript
.venv/bin/python scripts/clean_transcript.py --session "Course-Lecture1"

# Enhance a low-level recording
.venv/bin/python scripts/enhance_audio.py in.wav -o out.wav

# Enhance + re-transcribe (recommended for quiet/far-field audio)
.venv/bin/python scripts/postprocess_transcribe.py \
    --session "Course-Lecture1" --prompt "keyword1 keyword2"
```

### Optional: dual-track recording (room / system audio)

If the lecture plays videos or audio, record two tracks:

**Option A — real-time dual track (BlackHole)**

1. Install [BlackHole](https://existential.audio/blackhole/) (`brew install blackhole-2ch`)
2. Create a **Multi-Output Device** in Audio MIDI Setup (speakers + BlackHole 2ch) and select it as system output
3. Start dual-track recording:

```bash
.venv/bin/python scripts/record_and_transcribe.py --name "Course-Lecture1" --system-audio
```

Output: `Course-Lecture1-现场.wav` + `Course-Lecture1-旁白.wav`; each segment is labelled `[现场]` / `[旁白]`.

**Option B — record with OBS, transcribe later**

1. In OBS: output format **mkv**; assign microphone and desktop audio to different tracks
2. After class:

```bash
.venv/bin/python scripts/transcribe_file.py recording.mkv \
    --session "Course-Lecture1" --labels "room,system"
```

> 💡 On macOS 13+, OBS can capture system audio with ScreenCaptureKit, no virtual audio driver needed.
> For mixed-language content add `--language auto`.

### Optional: batch file transcription

```bash
.venv/bin/python scripts/transcribe_file.py lecture.mp3 --session "Lecture"
```

---

## Configuration

All settings live in [`config.yaml`](config.yaml). Device names and similar environment details are centralised there — the code contains no machine-specific names.

```yaml
transcribe:
  model: "mlx-community/whisper-large-v3-turbo"
  language: "zh"                    # zh / en / auto
  chunk_seconds: 45                 # latency bound for real-time mode
  initial_prompt: ""                # domain terms to improve recognition
  silence_rms_threshold: 0.0005     # layer 1: RMS gate
  flat_noise_cv_threshold: 0.1      # layer 2: steady-noise gate
  cv_min_rms: 0.0005
  no_speech_threshold: 0.7          # layer 3: Whisper no-speech threshold
  hallucination_silence_threshold: 2.0
  hallucination_filter: true        # layer 4: text filtering

audio:
  sample_rate: 16000
  channels: 1
  device: ""                        # "" = system default; or a preset key / device name
  device_presets:
    builtin: "Your built-in mic name"
    wireless: "Your wireless mic receiver name"
    system_audio: "BlackHole 2ch"
  input_volume: 100                 # set automatically by run.sh (macOS)

notes:
  model: "mlx-community/Qwen3-8B-4bit"
  chunk_size: 3500

output:
  dir: "output"
```

List your device names:

```bash
.venv/bin/python -c "import sounddevice; print(sounddevice.query_devices())"
```

### Anti-hallucination layers

Whisper hallucinates on silence/noise (e.g. "please like and subscribe"). This project filters it in layers:

| Layer | Mechanism | What it blocks |
|-------|-----------|----------------|
| 1 | RMS energy gate | pure silence / very low noise |
| 2 | Energy coefficient of variation (CV) | steady noise (fans, hum) |
| 3 | Whisper parameters (`condition_on_previous_text=False`, …) | hallucination generation and propagation |
| 4 | Hallucination phrase coverage + repetition detection | text that slips through |
| 5 | Language-purity filter | non-target-language fragments from low-SNR hallucinations |

Blocked segments stay in the document as markers, e.g. `> ⏭ 跳过：静音`, so the timeline remains traceable. Use `--no-hallucination-filter` to disable layer 4.

### Model selection

| Memory | Transcription | Notes |
|--------|---------------|-------|
| 16 GB | large-v3-turbo | Qwen3-8B-4bit |
| 24 GB | large-v3-turbo | Qwen3-8B-4bit or 14B-4bit |
| 32 GB+ | large-v3 | Qwen3-14B-4bit |

---

## Output

```
output/<session>/
├── <session>.wav                 # raw audio
├── <session>-转录.md             # raw real-time transcript
├── <session>-转录-清洗版.md      # cleaned transcript (recommended)
└── <session>-转录-增强版.md      # optional: after enhancement + re-transcription
```

Transcript format:

```markdown
# 课堂转录 — 2026-09-16 10:00

> 模型：mlx-community/whisper-large-v3-turbo · 准实时转录（分块处理）
> 音频文件：`lecture1.wav`

---

### [10:00:10] 段 1 [音频 00:00:00-00:08:00]

同学们好，从今天开始我们进入……
```

## Examples

`examples/` contains three demo courses (input transcript + slides, generated notes):

| Course | Content | Highlights |
|--------|---------|------------|
| [Physics](examples/物理/) | Newton's laws | concepts + inline formulas |
| [Math](examples/数学/) | Sequences and limits | ε-N definition + block LaTeX |
| [English](examples/英语/) | Relative clauses | mixed Chinese/English + tables |

Reproduce a demo:

```bash
.venv/bin/python scripts/generate_notes.py \
    --transcript "examples/数学/数学-转录.md" \
    --slides "examples/数学/数学-课件.txt" \
    --course "数学"
```

---

## Project structure

```
lecture-copilot/
├── run.sh                          # one-click: set input volume + start recording
├── config.yaml                     # all settings (models, devices, thresholds)
├── requirements.txt
├── scripts/
│   ├── record_and_transcribe.py    # recording + near-real-time transcription
│   ├── generate_notes.py           # local note generation
│   ├── transcribe_file.py          # batch/file transcription (OBS multi-track)
│   ├── clean_transcript.py         # cleaned transcript post-processing
│   ├── enhance_audio.py            # high-pass + RMS normalization
│   ├── postprocess_transcribe.py   # enhance + re-transcribe
│   ├── pause_segment.py            # silence-based segmentation (library)
│   ├── quality.py                  # audio checks + hallucination filtering
│   ├── audio_utils.py              # ffmpeg injection, WAV helpers
│   ├── config_utils.py             # config loading + device resolution
│   └── setup_check.py              # environment self-check
├── prompts/notes_prompt.md         # prompt design reference
├── examples/                       # demo courses
├── docs/SETUP.md                   # Chinese setup guide
└── output/                         # generated data (gitignored)
```

## Troubleshooting

<details>
<summary><b>No audio / permission error</b></summary>

macOS requires microphone permission for your terminal app: System Settings → Privacy & Security → Microphone. You will be prompted on first run.

</details>

<details>
<summary><b>No Homebrew/ffmpeg?</b></summary>

Not required. `imageio-ffmpeg` provides a static ffmpeg binary, and WAV files are read with the Python standard library.

</details>

<details>
<summary><b>Model download is slow</b></summary>

```bash
export HF_ENDPOINT=https://hf-mirror.com
```

Then download again. `run.sh` sets this and an offline mode automatically when the model is already cached.

</details>

<details>
<summary><b>Transcript quality is poor / many typos</b></summary>

Check the recorded level first (RMS and SNR are printed per segment in the log). Low-level or far-field audio is the main cause. Options:

1. Raise the input volume (config `audio.input_volume`, applied by `run.sh`)
2. Move the microphone closer to the speaker
3. Run `enhance_audio.py` / `postprocess_transcribe.py` before reading the transcript
4. Use `--device builtin` vs `--device wireless` and compare

</details>

<details>
<summary><b>Hallucinated phrases such as "please like and subscribe"</b></summary>

That is Whisper hallucinating on silence/noise. The built-in layers usually remove it. To be more aggressive, raise `silence_rms_threshold` in `config.yaml`; blocked segments are marked in the transcript.

</details>

---

## License

[MIT](LICENSE)

## Acknowledgements

- [mlx-whisper](https://github.com/ml-explore/mlx-examples) / [mlx-lm](https://github.com/ml-explore/mlx-lm) — local inference on Apple Silicon
- [Whisper](https://github.com/openai/whisper) — transcription model
- [Qwen](https://github.com/QwenLM/Qwen) — local note-generation model
