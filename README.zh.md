# Lecture Copilot

[English](README.md) | [简体中文](README.zh.md)

测试中的**完全本地**课堂录音、转录与笔记生成工具，基于 **mlx-whisper (large-v3-turbo)** 与 **mlx-lm (Qwen3)**。

> 🔒 **隐私优先**：录音、转录、笔记生成全部在本机完成，不调用任何云端 API，音频与文本不出本机。
> 🍎 **专为 Apple Silicon 优化**：基于 MLX 框架，M 系列芯片原生加速。

---

## 功能

### 🎙️ 录音 + 准实时转录

- 从麦克风录音，同时保存 WAV 音频文件
- 增量转录（默认 45 秒分块，可配置），延迟控制在一个分块内
- 实时追加到 Markdown 转录文档
- **多层防幻觉防御**：静音/噪声段自动跳过、幻觉文本自动过滤、语言纯度过滤
- **可选双轨录制**：区分「现场声音」与「系统音频」（视频/课件），转录中标注 `[现场]` / `[旁白]`
- **设备名集中配置在 `config.yaml`**，代码中不硬编码任何具体设备；可用 `--device builtin|wireless` 切换预设

### 🧹 转录后处理

- `clean_transcript.py` — 生成清洗版转录（`-转录-清洗版.md`）：去除实时清洗标记、再次执行叠加式清洗、修正尾段音频区间
- `enhance_audio.py` — 低电平录音增强：高通 120 Hz + RMS 归一化（不做降噪）
- `postprocess_transcribe.py` — 增强后二次转录，输出 `-转录-增强版.md`
- `transcribe_file.py` — 批量转录音频/视频文件（含 OBS 多音轨），可选停顿时长切分

### 📝 转录 + 课件 → 结构化笔记

- 读取转录文档与课件（PDF / 文本 / Markdown）
- 本地 Qwen3 分块提炼 → 合并生成结构化笔记
- 输出纯 Markdown，可直接粘贴到任何笔记软件

---

## 环境要求

- macOS 13.5+（Apple Silicon，M1 及以上）
- Python 3.10+
- 内存：转录约 2 GB；转录 + 笔记生成同时运行建议 16 GB
- 磁盘：模型缓存约 6 GB

## 安装

```bash
git clone https://github.com/FrozMN/lecture-copilot.git
cd lecture-copilot

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

> 国内网络建议使用 HuggingFace 镜像：
> ```bash
> export HF_ENDPOINT=https://hf-mirror.com
> ```

首次下载模型：

```bash
.venv/bin/python -c "
from huggingface_hub import snapshot_download
snapshot_download('mlx-community/whisper-large-v3-turbo')   # 约 1.5 GB
snapshot_download('mlx-community/Qwen3-8B-4bit')            # 约 4.5 GB
"
```

环境自检：

```bash
.venv/bin/python scripts/setup_check.py
```

---

## 快速开始（推荐）

`run.sh` 会读取 `config.yaml`、设置麦克风输入音量，然后启动录音 + 转录：

```bash
./run.sh --name "课程名-第1讲" --chunk 480 --duration 2400
```

- `--chunk 480` — 8 分钟分块（上下文更连贯，课后录制推荐）
- `--duration 2400` — 40 分钟后自动停止
- `--device builtin` / `--device wireless` — 使用 `config.yaml` 中的设备预设
- `Ctrl+C` 提前结束；最后一块会自动转录

### 手动分步

```bash
# 录音 + 转录
.venv/bin/python scripts/record_and_transcribe.py --name "课程名-第1讲"

# 生成笔记（课后）
.venv/bin/python scripts/generate_notes.py \
    --transcript "output/课程名-第1讲/课程名-第1讲-转录.md" \
    --slides "~/课件/第1讲.pdf" \
    --course "课程名"
```

### 清洗 / 增强 / 二次转录

```bash
# 生成清洗版转录
.venv/bin/python scripts/clean_transcript.py --session "课程名-第1讲"

# 低电平录音增强
.venv/bin/python scripts/enhance_audio.py in.wav -o out.wav

# 增强 + 二次转录（安静/远场录音推荐）
.venv/bin/python scripts/postprocess_transcribe.py \
    --session "课程名-第1讲" --prompt "术语1 术语2"
```

### 可选：双轨录制（现场 / 系统音频）

课堂上会播放视频或音频时，可分别录制两轨：

**方式 A：实时双轨（BlackHole）**

1. 安装 [BlackHole](https://existential.audio/blackhole/)（`brew install blackhole-2ch`）
2. 在「音频 MIDI 设置」中创建**多输出设备**（扬声器 + BlackHole 2ch），系统输出切到该设备
3. 启动双轨录制：

```bash
.venv/bin/python scripts/record_and_transcribe.py --name "课程名-第1讲" --system-audio
```

输出：`课程名-第1讲-现场.wav` + `课程名-第1讲-旁白.wav`，每段带 `[现场]` / `[旁白]` 标注。

**方式 B：OBS 录制后转录**

1. OBS 输出格式选 **mkv**；高级 → 音频中把麦克风与桌面音频分配到不同音轨
2. 课后转录：

```bash
.venv/bin/python scripts/transcribe_file.py 录制文件.mkv \
    --session "课程名-第1讲" --labels "现场,旁白"
```

> 💡 macOS 13+ 的 OBS 可直接用 ScreenCaptureKit 录制系统音频，无需虚拟声卡。
> 中英混合内容可加 `--language auto` 让 Whisper 自动检测。

### 可选：批量转录音频文件

```bash
.venv/bin/python scripts/transcribe_file.py 录音.mp3 --session "讲座"
```

---

## 配置

所有设置集中在 [`config.yaml`](config.yaml)。设备名等环境相关设置全部放在配置文件中，代码里没有写死的机器名。

```yaml
transcribe:
  model: "mlx-community/whisper-large-v3-turbo"
  language: "zh"                    # zh / en / auto
  chunk_seconds: 45                 # 准实时延迟上限
  initial_prompt: ""                # 专业术语注入（提升识别率）
  silence_rms_threshold: 0.0005     # 层1：RMS 静音阈值
  flat_noise_cv_threshold: 0.1      # 层2：稳态噪声检测
  cv_min_rms: 0.0005
  no_speech_threshold: 0.7          # 层3：Whisper 无语音判断
  hallucination_silence_threshold: 2.0
  hallucination_filter: true        # 层4：文本幻觉过滤

audio:
  sample_rate: 16000
  channels: 1
  device: ""                        # 留空=系统默认；也可填预设键 / 设备名
  device_presets:
    builtin: "你的内建麦克风名称"
    wireless: "你的无线麦接收器名称"
    system_audio: "BlackHole 2ch"
  input_volume: 100                 # run.sh 启动时自动设置（macOS）

notes:
  model: "mlx-community/Qwen3-8B-4bit"
  chunk_size: 3500

output:
  dir: "output"
```

查看本机设备名：

```bash
.venv/bin/python -c "import sounddevice; print(sounddevice.query_devices())"
```

### 防幻觉机制

Whisper 对静音/噪声输入会产生**幻觉**（如输出"请点赞订阅""感谢观看"）。本项目分层拦截：

| 层 | 机制 | 拦截目标 |
|----|------|----------|
| 1 | RMS 能量预检 | 纯静音、低电平底噪 |
| 2 | 能量变异系数（CV） | 白噪声/风扇声等稳态噪声 |
| 3 | Whisper 参数（`condition_on_previous_text=False` 等） | 减少幻觉生成与跨段传播 |
| 4 | 幻觉短语覆盖率 + 重复模式检测 | 漏网的幻觉文本 |
| 5 | 语言纯度过滤 | 低信噪比产生的非目标语言碎片 |

被拦截的段落在转录文档中以标记保留（如 `> ⏭ 跳过：静音`），时间线完整可追溯。
可用 `--no-hallucination-filter` 禁用第 4 层文本过滤。

### 模型选择建议

| 本机内存 | 转录模型 | 笔记模型 |
|----------|----------|----------|
| 16 GB | large-v3-turbo | Qwen3-8B-4bit |
| 24 GB | large-v3-turbo | Qwen3-8B-4bit 或 14B-4bit |
| 32 GB+ | large-v3 | Qwen3-14B-4bit |

---

## 输出格式

```
output/<会话>/
├── <会话>.wav                  # 原始音频
├── <会话>-转录.md              # 原始实时转录
├── <会话>-转录-清洗版.md       # 清洗版（推荐阅读）
└── <会话>-转录-增强版.md       # 可选：增强 + 二次转录
```

转录文档格式：

```markdown
# 课堂转录 — 2026-09-16 10:00

> 模型：mlx-community/whisper-large-v3-turbo · 准实时转录（分块处理）
> 音频文件：`课程名-第1讲.wav`

---

### [10:00:10] 段 1 [音频 00:00:00-00:08:00]

同学们好，从今天开始我们进入……
```

## 示例课程

`examples/` 包含三个模拟课程 demo（输入：转录 + 课件；输出：生成的笔记）：

| 课程 | 内容 | 特点 |
|------|------|------|
| [物理](examples/物理/) | 牛顿运动定律 | 物理概念 + 行内公式 |
| [数学](examples/数学/) | 数列与函数极限 | ε-N 语言 + 块级 LaTeX |
| [英语](examples/英语/) | 定语从句语法 | 中英混合 + 表格（无公式） |

复现测试：

```bash
.venv/bin/python scripts/generate_notes.py \
    --transcript "examples/数学/数学-转录.md" \
    --slides "examples/数学/数学-课件.txt" \
    --course "数学"
```

---

## 项目结构

```
lecture-copilot/
├── run.sh                          # 一键启动：设置输入音量 + 开始录音
├── config.yaml                     # 全部设置（模型、设备、阈值）
├── requirements.txt
├── scripts/
│   ├── record_and_transcribe.py    # 录音 + 准实时转录
│   ├── generate_notes.py           # 本地笔记生成
│   ├── transcribe_file.py          # 批量/文件转录（OBS 多音轨）
│   ├── clean_transcript.py         # 清洗版转录后处理
│   ├── enhance_audio.py            # 高通 + RMS 归一化
│   ├── postprocess_transcribe.py   # 增强 + 二次转录
│   ├── pause_segment.py            # 停顿切分（库）
│   ├── quality.py                  # 音频质检 + 幻觉过滤
│   ├── audio_utils.py              # ffmpeg 注入、WAV 工具
│   ├── config_utils.py             # 配置加载 + 设备名解析
│   └── setup_check.py              # 环境自检
├── prompts/notes_prompt.md         # Prompt 设计与定制参考
├── examples/                       # 示例课程（三个 demo）
├── docs/SETUP.md                   # 环境配置详解
└── output/                         # 输出（gitignore）
```

## 常见问题

<details>
<summary><b>录音没有声音 / 报权限错误？</b></summary>

macOS 需要在「系统设置 → 隐私与安全性 → 麦克风」中授权你使用的终端 App。首次运行通常会弹出请求。

</details>

<details>
<summary><b>没装 Homebrew / ffmpeg？</b></summary>

不需要。本项目通过 `imageio-ffmpeg` 提供静态 ffmpeg 二进制，WAV 文件用 Python 标准库直读。

</details>

<details>
<summary><b>模型下载太慢？</b></summary>

使用镜像：`export HF_ENDPOINT=https://hf-mirror.com` 后重新下载。模型已缓存时 `run.sh` 会自动启用离线加载。

</details>

<details>
<summary><b>转录质量差 / 错字多？</b></summary>

先看录音电平（日志中会打印每段的 RMS/SNR）。低电平或远场是主因，可尝试：

1. 提高输入音量（`config.yaml` 的 `audio.input_volume`，`run.sh` 自动应用）
2. 让麦克风靠近讲者
3. 转录前先跑 `enhance_audio.py` / `postprocess_transcribe.py`
4. 对比 `--device builtin` 与 `--device wireless`

</details>

<details>
<summary><b>出现"请点赞订阅""感谢观看"之类的句子？</b></summary>

这是 Whisper 在静音/噪声段的幻觉，项目已内置分层防御。若仍有漏网，可调高 `config.yaml` 中的 `silence_rms_threshold`；被拦截的段落在转录文档中有标记。

</details>

---

## 许可

[MIT](LICENSE)

## 致谢

- [mlx-whisper](https://github.com/ml-explore/mlx-examples) / [mlx-lm](https://github.com/ml-explore/mlx-lm) — Apple Silicon 本地推理
- [Whisper](https://github.com/openai/whisper) — 转录模型
- [Qwen](https://github.com/QwenLM/Qwen) — 本地笔记生成模型
