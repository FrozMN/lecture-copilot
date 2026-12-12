# 环境与依赖

> 本项目完全本地运行，无需云端 API Key。

## 系统要求

- macOS 13.5+（Apple Silicon，M 系列芯片）
- Python 3.10+
- 内存：转录需 ~2GB；转录+笔记生成同时运行建议 16GB+
- 磁盘：模型缓存约 6GB（whisper 1.5GB + Qwen3-8B 4.5GB）

## 依赖说明

| 包 | 用途 |
|----|------|
| mlx-whisper | 语音转录（Apple Silicon 原生） |
| mlx-lm | 本地 LLM 推理 |
| sounddevice | 麦克风采集 |
| numpy | 音频数组处理 |
| pypdf | 课件 PDF 提取 |
| imageio-ffmpeg | 静态 ffmpeg 二进制（无 Homebrew 环境的替代方案） |
| pyyaml | 配置读取 |

## 无 ffmpeg 环境适配

若本机没有 Homebrew/ffmpeg（例如全新 Mac），本项目有双保险：

1. `imageio-ffmpeg` 提供静态 ffmpeg 二进制，`audio_utils.ensure_ffmpeg_on_path()` 自动注入 PATH — 支持 MP3/M4A 等格式
2. WAV 文件用 Python 标准库 `wave` 直读为 numpy 数组，完全绕过 ffmpeg

因此录音（WAV 直写）与转录全流程无需系统级依赖。

## 模型下载

### 快速方式（自动，需模型可下载）

首次运行脚本时会自动下载模型（从 HuggingFace）。

### 手动预下载（推荐，便于控制）

```bash
# 国内网络建议先设镜像
export HF_ENDPOINT=https://hf-mirror.com

.venv/bin/python -c "
from huggingface_hub import snapshot_download
# 转录模型（必装，1.5GB）
snapshot_download('mlx-community/whisper-large-v3-turbo')
# 笔记生成模型（必装，4.5GB）
snapshot_download('mlx-community/Qwen3-8B-4bit')
"
```

模型缓存位置：`~/.cache/huggingface/hub/`

### 模型大小参考

| 模型 | 大小 | 说明 |
|------|------|------|
| whisper-large-v3-turbo | ~1.5GB | 转录默认，速度/精度平衡 |
| whisper-large-v3 | ~3GB | 转录高精度版 |
| Qwen3-8B-4bit | ~4.5GB | 笔记生成默认（16GB 内存可用） |
| Qwen3-14B-4bit | ~8GB | 笔记生成高质量版（24GB+ 内存） |

## 麦克风权限

首次运行录音脚本时，macOS 会弹出权限请求：
**系统设置 → 隐私与安全性 → 麦克风 → 允许 Terminal（或你使用的终端 App）**

若未弹窗，手动添加终端到麦克风权限列表。

## 环境自检

```bash
.venv/bin/python scripts/setup_check.py
```

输出示例：

```
==================================================
Lecture Copilot 环境自检
==================================================
✅ Python 3.14.5

── 依赖 ──
✅ 依赖 mlx_whisper
✅ 依赖 mlx_lm
...

── 音频环境 ──
✅ ffmpeg 静态二进制: .../imageio_ffmpeg/binaries/ffmpeg-macos-aarch64-v7.1
✅ 音频输入设备 2 个，系统默认: <你的麦克风名称>

── 模型缓存 ──
✅ Whisper large-v3-turbo (~1.5GB) 已缓存（1.5GB）
✅ Qwen3-8B-4bit (~4.5GB) 已缓存（4.3GB）

提示：首次录音需在「系统设置 → 隐私与安全性 → 麦克风」授权终端。
```

---

## 配置与功能速查

### 设备与音量配置（config.yaml）

设备名全部集中在 `config.yaml`，代码中不硬编码任何具体设备：

```yaml
audio:
  device: ""                 # 留空=系统默认；也可填设备名或预设键（builtin / wireless）
  device_presets:            # 按自己的机器修改设备名
    builtin: "你的内建麦克风名称"
    wireless: "你的无线麦接收器名称"
    system_audio: "BlackHole 2ch"   # 双轨录制的第二轨
  input_volume: 100          # 录音前自动设置输入音量（macOS；0=不调整）
```

查看本机设备名：

```bash
.venv/bin/python -c "import sounddevice; print(sounddevice.query_devices())"
```

临时切换设备（不改配置）：

```bash
.venv/bin/python scripts/record_and_transcribe.py --name "课程" --device wireless
```

### 防幻觉配置（config.yaml）

课堂远场录音下，Whisper 易产生幻觉（输出"请点赞订阅"、"感谢观看"）。项目内置四层防御，配置项：

```yaml
transcribe:
  # 层1：RMS 能量阈值（低于此值视为静音跳过；0 = 禁用）
  silence_rms_threshold: 0.0005
  # 层2：稳态噪声检测（能量变异系数；实测语音 CV≥0.14 vs 噪声 ≈0.017）
  flat_noise_cv_threshold: 0.1
  cv_min_rms: 0.0005
  # 层3：Whisper 参数
  no_speech_threshold: 0.7
  hallucination_silence_threshold: 2.0
  # 层4：文本幻觉过滤（强特征短语任何位置清洗 + 弱特征词仅高覆盖率清洗）
  hallucination_filter: true
```

> 📌 阈值标定基于真实课堂录音：**不同录音环境电平跨度可达 30 倍**（0.0014–0.045）。
> 若你的课堂录音电平异常低，可再降低 `silence_rms_threshold`。

### 三种录音/转录模式

| 模式 | 命令 | 说明 |
|------|------|------|
| 单轨实时 | `record_and_transcribe.py --name xxx` | 麦克风 → 准实时转录（设备取 config.audio.device） |
| 指定设备 | `record_and_transcribe.py --name xxx --device wireless` | 临时切换麦克风（预设键或设备名） |
| 双轨实时 | `record_and_transcribe.py --name xxx --system-audio` | 现场（麦克风）+ 旁白（config 中 system_audio 设备），标注 `[现场]`/`[旁白]` |
| 文件批量 | `transcribe_file.py file.mkv --session xxx --labels "现场,旁白"` | 支持 OBS 多音轨（mkv/mp4） |

### 后处理工具（清洗 / 增强 / 二次转录）

| 工具 | 用途 | 示例 |
|------|------|------|
| `clean_transcript.py` | 生成清洗版转录（去实时标记 + 叠加式清洗 + 尾段时间修正） | `clean_transcript.py --session "课程-第1讲"` |
| `enhance_audio.py` | 低电平录音增强：高通 120Hz + RMS 归一化 | `enhance_audio.py in.wav -o out.wav` |
| `postprocess_transcribe.py` | 增强 + 二次转录，输出 `<会话>-转录-增强版.md` | `postprocess_transcribe.py --session "课程-第1讲" --prompt "术语"` |

> 低电平/远场录音（例如 USB 无线麦）建议先跑增强再二次转录，可读性通常明显提升。

### 分块时长选择

| 场景 | 推荐 | 效果 |
|------|------|------|
| 准实时（延迟敏感） | 45 秒 | 延迟 < 1 分钟；远场下碎片化 |
| 课后/非实时（质量优先） | **8 分钟（480s）** | 上下文连贯性显著更好 |
| 定时录制 | 加 `--duration 秒数` | 到点自动停止 |

### 录音质量决定一切（实测结论）

- 增益处理（+10dB/+20dB/高通+增益）**无法拯救**低信噪比录音——幻觉不减
- 同一课程内：RMS 0.0024 的段落质量可用，0.0012 的段落几乎全是幻觉
- **提高信噪比（电脑靠近讲台/用外接麦克风）是唯一有效手段**

---

## 语言选项说明

### language 参数（已有）

| 选项 | 含义 | 适用 |
|------|------|------|
| `--language zh` | 强制中文解码（**默认**） | 中文课程 |
| `--language en` | 强制英文解码 | 英文课程 |
| `--language auto` | 自动检测每段语言 | 多语言混合场景（中文课**不推荐**：可能误判） |

配置文件中对应 `transcribe.language`。

### 语言纯度过滤（自动生效）

**重要认知**：中文课程转录中出现的俄语/韩语/日语碎片**不是语言设置问题**，而是低信噪比下 Whisper 的**多语言幻觉**（噪声段随机激活训练数据中的多语言 token）。`language=zh` 已是最强约束。

解法是**语言纯度过滤**（`quality.py`，默认启用）：

| 检测 | 规则 | 理由 |
|------|------|------|
| 西里尔字符（俄语） | 连续 **2+** → 清洗 | 中文课不会出现俄语 |
| 谚文（韩语） | 连续 **2+** → 清洗 | 同上 |
| 日语假名 | 连续 **3+** → 清洗 | 保护"の"等中文网络用法 |

清洗后若内容不足或乱码主导 → 整段丢弃；否则保留并标注。

> 注意：用汉字书写的日语（如"他の関係"）无法通过字符集检测——这是字符集方法的固有局限。

---

## ⭐ 录音电平提升（零代码，强烈建议课前执行）

**背景**：macOS 的麦克风输入音量默认可能只有 **50%**，这是课堂录音电平偏低（RMS 0.001-0.002）的直接原因之一。

**解决方案**（一行命令，无需改代码）：

```bash
osascript -e "set volume input volume 100"
```

**实测效果**（Apple Silicon Mac 内建麦克风，严格 A/B 测试）：
- 音量 50% → RMS 0.0001（环境基准）
- 音量 100% → RMS 0.0005
- **增益约 5 倍（+14dB）**

**使用建议**：
- 每次录音前执行一次（或在 Terminal 配置中固化）
- 验证当前值：`osascript -e "input volume of (get volume settings)"`
- 预期效果：课堂录音 RMS 从 0.0013–0.0024 提升至 0.0065–0.012（接近"好电平"水平）

**其他零代码选项**（备选）：
- 「音频 MIDI 设置」→ 选中麦克风 → 检查有无「输入音量」滑块（内建麦克风可能没有）
- 控制中心 → 麦克风模式 → 语音隔离（对 PortAudio 直采可能不生效，需实测）
- OBS 增益滤镜（文件录制流程，失去实时转录）

---

## 转录质量优化实验结论（2026-09-29）

### ✅ 有效方案

| 方案 | 效果 | 使用方式 |
|------|------|----------|
| **停顿时长切分** | 内容 +54%、片段更连贯（实验验证） | `transcribe_file.py --pause-segment` |
| 输入音量 100% | +16-18dB 电平 | `./run.sh` 自动设置 |

**停顿时长切分**原理：基于静音间隙（默认 ≥0.6s）把音频切成自然语义段（平均 11s），
每段独立转录——避免固定分块在句子中间切断，段间静音间隔让 Whisper 处理更准确。

```bash
# 课后转录时启用（推荐用于已有录音的重新转录）
.venv/bin/python scripts/transcribe_file.py 录音.wav --session "课程" --pause-segment
```

### ❌ 无效/有害方案（已实验排除）

| 方案 | 结果 |
|------|------|
| afftdn（FFT 降噪） | ❌ 引入大量新重复伪影 |
| anlmdn（非局部均值降噪） | ❌ 外语碎片+重复 |
| 增益后处理（+10/+20dB） | ❌ 放大噪声，无效 |

> 核心认知：**后处理无法补救信噪比问题**。有效手段只有两类：
> ① 提高信号质量（音量/靠近声源）；② 优化切分与转录策略（停顿切分）。

### 说话人分离（调研结论）

Whisper 原生不支持。可行路径：
- pyannote.audio（本地 CPU 推理，需 HF token 下载模型；需安装 torch）
- MLX 移植版（仅 segmentation 部分）
- 轻量替代：MFCC 特征聚类（精度有限）

课堂场景建议：单说话人为主时无必要；如需"旁白"分离，双轨录制（`--system-audio`）已覆盖。
