#!/bin/bash
# ══════════════════════════════════════════════════════════════
# Lecture Copilot 一键启动脚本
#
# 功能：
#   1. 课前默认设置（麦克风输入音量 100%——实测可提升约 +14dB）
#   2. 启动录音 + 准实时转录
#
# 用法：
#   ./run.sh --name "课程名-第N讲" [--duration 2400] [--chunk 480] [其他参数]
#
# 示例：
#   ./run.sh --name "系统科学-第三讲" --chunk 480 --duration 2400
#   ./run.sh --name "思政课" --duration 300                      # 5 分钟测试
#   ./run.sh --name "课程" --system-audio                        # 双轨录制
#
# 查看全部参数：
#   ./run.sh --help
# ══════════════════════════════════════════════════════════════

set -e
cd "$(dirname "$0")"

# ── 0. 环境修复（2026-11-12 实测）────────────────────────────
# ① 部分终端环境把 NO_PROXY 设为 "...,::1,[::1]" 形式，httpx 解析代理挂载时
#    会报 InvalidURL: Invalid port ':1]' → 模型加载线程直接崩溃。
#    启动时移除，避免启动失败（模型加载不再依赖代理）。
unset NO_PROXY no_proxy
# ② HuggingFace 镜像（模型已缓存时不会联网；可被外部环境变量覆盖）
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
# ③ 模型已缓存且未指定其他模型时强制离线加载：跳过联网校验，启动更快、更稳
if [ -d "$HOME/.cache/huggingface/hub/models--mlx-community--whisper-large-v3-turbo" ] \
   && [[ " $* " != *" --model "* ]]; then
    export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
fi

# ── 1. 课前默认设置 ──────────────────────────────────────────
echo "══════════════════════════════════════════════════"
echo "  课前设置"
echo "══════════════════════════════════════════════════"

# 输入音量 → config.yaml 中的 audio.input_volume（默认 100%，实测增益约 +14dB）
INPUT_VOLUME=$(.venv/bin/python -c "import sys; sys.path.insert(0,'scripts'); from config_utils import get; print(int(get('audio','input_volume') or 100))" 2>/dev/null || echo 100)
if [ "$INPUT_VOLUME" -gt 0 ] && command -v osascript >/dev/null 2>&1; then
    BEFORE=$(osascript -e "input volume of (get volume settings)" 2>/dev/null || echo "?")
    osascript -e "set volume input volume ${INPUT_VOLUME}" 2>/dev/null || true
    AFTER=$(osascript -e "input volume of (get volume settings)" 2>/dev/null || echo "?")
    echo "  麦克风输入音量: ${BEFORE}% → ${AFTER}%（目标 ${INPUT_VOLUME}%）"
else
    echo "  跳过输入音量设置（非 macOS 或 input_volume=0）"
fi

# 检查录音进程冲突
if pgrep -f "record_and_transcribe.py" > /dev/null 2>&1; then
    echo ""
    echo "  ⚠ 检测到已有录音进程在运行！"
    echo "  如需停止：pkill -f record_and_transcribe.py"
    echo ""
    read -p "  仍要继续？(y/N) " -n 1 -r
    echo
    [[ ! $REPLY =~ ^[Yy]$ ]] && exit 1
fi

echo ""
echo "══════════════════════════════════════════════════"
echo "  启动录音转录"
echo "══════════════════════════════════════════════════"

# ── 2. 启动录音转录（参数透传） ──────────────────────────────
exec .venv/bin/python scripts/record_and_transcribe.py "$@"
