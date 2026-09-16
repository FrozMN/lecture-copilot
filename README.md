# Lecture Copilot

测试中的基于 **mlx-whisper (large-v3-turbo)** + **mlx-lm (Qwen3)** 的**完全本地**课堂录音转录与笔记生成工具。

> 🔒 **隐私优先**：录音、转录、笔记生成全部在本机完成，不调用任何云端 API，音频与文本不出本机。
> 🍎 **专为 Apple Silicon 优化**：基于 MLX 框架，M 系列芯片原生加速。

---

## 功能

### 🎙️ 录音 + 准实时转录

- 麦克风录音，同步保存 WAV 音频文件
- 每 45 秒（可配置）分段转录，延迟 < 1 分钟
- 实时追加到 Markdown 转录文档

### 📝 转录 + 课件 → 结构化笔记

- 读取转录文档与课件（PDF / 文本 / Markdown）
- 本地 Qwen3 分块提炼 → 合并生成结构化笔记
- 输出纯 Markdown（可直接粘贴到任何笔记软件，或导出为指定格式）

---

## 快速开始

### 1. 环境要求

- macOS 13.5+（Apple Silicon，M1 及以上）
- Python 3.10+
- 内存：转录需 ~2GB；转录+笔记生成同时运行建议 16GB
- 磁盘：模型缓存约 6GB

### 2. 安装

```bash
git clone <repo-url> lecture-copilot
cd lecture-copilot

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

> 国内网络建议使用 HuggingFace 镜像下载模型：
> ```bash
> export HF_ENDPOINT=https://hf-mirror.com
> ```

### 3. 下载模型（首次）

```bash
.venv/bin/python -c "
from huggingface_hub import snapshot_download
snapshot_download('mlx-community/whisper-large-v3-turbo')   # 1.5GB
snapshot_download('mlx-community/Qwen3-8B-4bit')            # 4.5GB
"
```

### 4. 环境自检

```bash
.venv/bin/python scripts/setup_check.py
```

### 5. 使用

**功能 1：录音 + 转录**（Ctrl+C 结束，最后一段自动转录）

```bash
.venv/bin/python scripts/record_and_transcribe.py --name "课程名-第1讲"
```

**功能 2：生成笔记**（录音结束后）

```bash
.venv/bin/python scripts/generate_notes.py \
    --transcript "output/课程名-第1讲/课程名-第1讲-转录.md" \
    --slides "~/课件/第1讲.pdf" \
    --course "课程名"
```

---

## 示例课程

`examples/` 目录包含三个模拟课程 demo（输入数据 + 生成的笔记），可直接查看效果或用作测试：

| 课程 | 内容 | 特点 |
|------|------|------|
| [物理](examples/物理/) | 牛顿运动定律 | 物理概念 + 行内公式 |
| [数学](examples/数学/) | 数列与函数极限 | ε-N 语言 + 块级 LaTeX 公式 |
| [英语](examples/英语/) | 定语从句语法 | 中英混合 + 语法表格（无公式） |

每个 demo 包含：

```
<课程>/
├── <课程>-转录.md    # 模拟转录（格式同工具输出）
├── <课程>-课件.txt    # 模拟课件
└── <课程>-笔记.md    # 工具生成的笔记
```

**复现测试**：

```bash
.venv/bin/python scripts/generate_notes.py \
    --transcript "examples/数学/数学-转录.md" \
    --slides "examples/数学/数学-课件.txt" \
    --course "数学"
```

---

## 示例输出

完整示例见 [examples/数学/](examples/数学/)（输入：转录 + 课件；输出：笔记）。

转录文档格式：

```markdown
# 课堂转录 — 2026-09-16 10:00

> 模型：mlx-community/whisper-large-v3-turbo · 准实时转录（分块处理）
> 音频文件：数学.wav

---

### [10:00:10] 段 1

同学们好，从今天开始我们进入数学最基础也是最重要的概念：极限。整个微积分都建立在极限的基础上……

### [10:01:20] 段 2

但是"越来越接近"这个说法不够严格……所以我们需要引入严格的定义，就是我们常说的 epsilon-N 语言……
```

生成的笔记（节选）：

```markdown
# 数学 课堂笔记

> 日期：2026-09-16 · 转录：`数学-转录.md` · 课件：`数学-课件.txt`

---

## 一句话总结

本次课程围绕数学中"函数的极限"展开，重点讲解了数列极限、函数极限的定义、重要极限及其应用。

## 核心概念

- **极限**：数学中最基础的概念，导数、积分、级数均建立在极限基础上。
- **数列极限**：若通项无限趋近于某个值，则称该数列收敛于该值。
- **epsilon-N 语言**：严格定义极限的方式——对任意 ε > 0，存在 N，使 n > N 时 |a_n - L| < ε。

## 重点内容

### 一、数列的极限

$$ \lim_{n \to \infty} a_n = A $$

...
```

> 数学类课程自动保留 LaTeX 公式；语言类课程（如 [英语](examples/英语/)）则以表格/列表呈现规则，不输出公式小节。

---

## 配置

编辑 `config.yaml`：

```yaml
transcribe:
  model: "mlx-community/whisper-large-v3-turbo"
  language: "zh"          # zh / en / auto
  chunk_seconds: 45       # 分块时长 = 延迟上限
  initial_prompt: ""      # 专业术语注入（提升识别率）

notes:
  model: "mlx-community/Qwen3-8B-4bit"
  chunk_size: 3500        # 转录分块字符数
```

### 模型选择建议

| 本机内存 | 转录模型 | 笔记模型 |
|----------|----------|----------|
| 16GB | large-v3-turbo | Qwen3-8B-4bit |
| 24GB | large-v3-turbo | Qwen3-8B-4bit 或 14B-4bit |
| 32GB+ | large-v3 | Qwen3-14B-4bit |

---

## 性能（M4 24GB 实测）

| 环节 | 性能 |
|------|------|
| 转录（large-v3-turbo） | ~3× 实时（10s 音频 3s 完成） |
| 笔记生成（Qwen3-8B-4bit） | ~26 字/秒 |
| 一节 45 分钟课程 | 转录 ~15 分钟 + 笔记生成 ~3-5 分钟 |

---

## 常见问题

<details>
<summary><b>录音没有声音 / 报权限错误？</b></summary>

macOS 需要在「系统设置 → 隐私与安全性 → 麦克风」中授权你使用的终端 App。首次运行时通常会弹出请求。

</details>

<details>
<summary><b>没有安装 Homebrew/ffmpeg？</b></summary>

不需要。本项目通过 `imageio-ffmpeg` 提供静态 ffmpeg 二进制，且 WAV 文件用 Python 标准库直读，全流程无系统级依赖。

</details>

<details>
<summary><b>模型下载太慢？</b></summary>

使用镜像：`export HF_ENDPOINT=https://hf-mirror.com` 后重新下载。

</details>

<details>
<summary><b>转录识别专业术语不准？</b></summary>

用 `--prompt` 注入术语表：
```bash
.venv/bin/python scripts/record_and_transcribe.py --name "数学" \
  --prompt "极限 数列 函数 epsilon-N语言"
```

</details>

<details>
<summary><b>想用更高精度的模型？</b></summary>

转录：`--model mlx-community/whisper-large-v3`（精度最高，速度较慢）
笔记：修改 `config.yaml` 中 `notes.model` 为 `mlx-community/Qwen3-14B-4bit`（需 ≥24GB 内存）

</details>

---

## 项目结构

```
lecture-copilot/
├── config.yaml                    # 配置
├── requirements.txt               # 依赖
├── scripts/
│   ├── record_and_transcribe.py   # 功能1：录音+准实时转录
│   ├── generate_notes.py          # 功能2：本地生成笔记
│   ├── audio_utils.py             # 音频工具（ffmpeg 注入、WAV 直读）
│   ├── config_utils.py            # 配置加载
│   └── setup_check.py             # 环境自检
├── prompts/
│   └── notes_prompt.md            # Prompt 设计与定制参考
├── examples/                      # 示例课程（三个 demo）
│   ├── 物理/
│   ├── 数学/
│   └── 英语/
├── docs/
│   └── SETUP.md                   # 环境配置详解
└── output/                        # 输出（gitignore）
```

---

## 许可

[MIT](LICENSE)
