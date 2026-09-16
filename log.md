# 开发日志

Lecture Copilot 项目开发记录。

---

## [2026-09-16 22:10] 项目创建与初版实现

- 部署完全本地的课堂录音转录+笔记生成工具链（无云端 API 依赖）
- 新建：
  - `scripts/record_and_transcribe.py` — 功能1：录音 + 准实时转录（45s 分块，延迟<1分钟）
  - `scripts/generate_notes.py` — 功能2：转录+课件 → 本地 Qwen3 生成笔记（map-reduce）
  - `scripts/audio_utils.py` — 音频工具（静态 ffmpeg 注入 + WAV 标准库直读）
  - `scripts/setup_check.py` — 环境自检
  - `config.yaml` / `README.md` / `docs/SETUP.md` / `prompts/notes_prompt.md`
- 技术要点：
  - 本机无 Homebrew/ffmpeg → 用 imageio-ffmpeg 静态二进制 + WAV 标准库直读双方案解决
  - 模型经 hf-mirror.com 镜像下载：whisper-large-v3-turbo (1.5GB) + Qwen3-8B-4bit (4.3GB)
- 实测数据：
  - 转录 ~3× 实时（中英文均准确）
  - Qwen3-8B 生成 ~26 字/秒（超预期）
  - 端到端 demo 跑通，笔记质量含结构化表格/LaTeX 公式/待确认标注
- 隐私设计：音频与文本完全不出本机

## [2026-09-16 23:30] 开源化改造

- 移除输出中的 frontmatter（转录与笔记均输出纯 Markdown）
- 新增 `scripts/config_utils.py`（config.yaml 正式生效，命令行参数优先）
- 新增 `LICENSE`（MIT 模板）、`.gitignore`（忽略 venv/output/音频）
- 重写 `README.md`（开源风格：功能/快速开始/配置/FAQ/模型选型表）
- 更新 `docs/SETUP.md`、`prompts/notes_prompt.md`、`config.yaml`、`requirements.txt`（只列直接依赖）
- 修复模型输出标题层级（后处理将 H1 降级为 H2）
- Git 仓库初始化（待用户替换 LICENSE 署名后提交）

## [2026-09-16 23:50] 示例课程 demo 重建

- 新建 `examples/` 三个通用课程 demo（替换原专业领域测试）：
  - 大学物理-第1讲（牛顿运动定律）：含行内公式
  - 高等数学-第1讲（数列与函数极限）：含 ε-N 语言与块级 LaTeX 公式
  - 高中英语-第1讲（定语从句）：中英混合+语法表格
- `.gitignore`：新增 `docs/GITHUB_PUBLISHING.md`（内部文档不发布）
- `generate_notes.py` prompt 优化：结构建议区分课程类型（公式小节仅数学/理科课程输出，语言类课程省略）
- 三个 demo 均通过测试，笔记质量验证通过

## [2026-09-17 00:10] demo 重命名

- 课程 demo 与真实教学场景有出入（作为测试内容仍有效），重命名为更中性的课程名：
  - `大学物理-第1讲/` → `物理/`
  - `高等数学-第1讲/` → `数学/`
  - `高中英语-第1讲/` → `英语/`
- 同步更新全部文件内容引用（笔记标题、转录/课件文件名引用、音频文件名、课件标题）
- `README.md` 示例课程表格与项目结构同步更新
- 英语 demo 复现测试通过（新路径兼容）
- Git 待提交 21 个文件

