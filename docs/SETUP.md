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
✅ 音频输入设备 2 个，默认: MacBook Air麦克风

── 模型缓存 ──
✅ Whisper large-v3-turbo (~1.5GB) 已缓存（1.5GB）
✅ Qwen3-8B-4bit (~4.5GB) 已缓存（4.3GB）

提示：首次录音需在「系统设置 → 隐私与安全性 → 麦克风」授权终端。
```
