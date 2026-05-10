#!/usr/bin/env bash
# Zasbiz Pi installer — Raspberry Pi OS Bookworm / Ubuntu / Debian.
#
# What it does:
#   1. apt installs system deps (python venv, portaudio, espeak-ng, libnotify, etc.)
#   2. installs Node.js + Claude Code CLI (if missing)
#   3. creates a Python venv inside this folder, pip installs requirements
#   4. drops CLAUDE.md (Zasbiz persona) into ~/.claude/
#   5. registers the zasbiz MCP server with Claude Code (--scope user)
#   6. installs a systemd --user unit for the autonomy daemon
#
# Run as the regular user (NOT root):
#   bash setup.sh

set -euo pipefail

cd "$(dirname "$0")"
WORKDIR="$(pwd)"

if [ "$(id -u)" -eq 0 ]; then
    echo "Run this as a regular user, not root. Sudo is invoked where needed."
    exit 1
fi

# ---------- 1. system packages ----------
echo "==> [1/6] Installing system packages (sudo apt) ..."
sudo apt-get update -qq
sudo apt-get install -y \
    python3 python3-venv python3-pip python3-dev \
    portaudio19-dev libsndfile1 \
    espeak-ng \
    libnotify-bin \
    ffmpeg \
    build-essential pkg-config \
    curl ca-certificates \
    sox alsa-utils

# ---------- 2. Node + Claude Code ----------
echo "==> [2/6] Installing Node.js + Claude Code CLI if missing ..."
if ! command -v node >/dev/null 2>&1; then
    curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
    sudo apt-get install -y nodejs
fi
if ! command -v claude >/dev/null 2>&1; then
    sudo npm install -g @anthropic-ai/claude-code
fi
echo "   node: $(node --version 2>/dev/null || echo missing)"
echo "   claude: $(claude --version 2>/dev/null || echo missing)"

# ---------- 3. Python venv ----------
echo "==> [3/6] Creating Python venv at $WORKDIR/.venv ..."
if [ ! -d ".venv" ]; then
    python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip --quiet
pip install -r requirements.txt --quiet
PYTHON_BIN="$WORKDIR/.venv/bin/python"

# ---------- 4. CLAUDE.md persona ----------
echo "==> [4/6] Installing Zasbiz persona at ~/.claude/CLAUDE.md ..."
mkdir -p "$HOME/.claude"
if [ -f "$HOME/.claude/CLAUDE.md" ]; then
    echo "   ~/.claude/CLAUDE.md already exists — leaving it alone."
    echo "   (compare with $WORKDIR/CLAUDE.md and merge manually if you want.)"
else
    cp CLAUDE.md "$HOME/.claude/CLAUDE.md"
    echo "   installed."
fi

# ---------- 5. Claude Code MCP registration ----------
echo "==> [5/6] Registering zasbiz MCP server with Claude Code ..."
if claude mcp list 2>/dev/null | grep -q '^zasbiz:'; then
    echo "   already registered — replacing"
    claude mcp remove zasbiz -s user >/dev/null 2>&1 || true
fi
if claude mcp add --scope user zasbiz "$PYTHON_BIN" -- -m zasbiz.mcp_server; then
    echo "   registered."
else
    echo "   FAILED (probably not logged in yet). Run 'claude' first to OAuth, then re-run this step:"
    echo "       claude mcp add --scope user zasbiz \"$PYTHON_BIN\" -- -m zasbiz.mcp_server"
fi

# ---------- 6. systemd user unit for autonomy ----------
echo "==> [6/6] Installing systemd --user unit ..."
SYSTEMD_DIR="$HOME/.config/systemd/user"
mkdir -p "$SYSTEMD_DIR"
sed -e "s|@VENV_PYTHON@|$PYTHON_BIN|g" \
    -e "s|@WORKDIR@|$WORKDIR|g" \
    systemd/zasbiz-autonomy.service \
    > "$SYSTEMD_DIR/zasbiz-autonomy.service"
systemctl --user daemon-reload || true

cat <<EOF

==============================================================
  ZASBIZ INSTALLED on this Pi
==============================================================

Next steps you do manually:

  1. Log in to Claude Code (one time, OAuth via browser):
       claude
     then follow the prompt. After login, run 'claude /status'
     to confirm you're on your Max plan.

  2. Verify Zasbiz MCP server is connected:
       claude mcp list
     should show:  zasbiz: ... - Connected

  3. Start the autonomy daemon (always-on scheduler/watchers):
       systemctl --user enable --now zasbiz-autonomy
       systemctl --user status zasbiz-autonomy

  4. Make sure user services start at boot (no SSH login required):
       sudo loginctl enable-linger \$USER

  5. Talk to Zasbiz from any directory:
       claude

  6. (Optional) Voice daemon — wake-word or push-to-talk:
       source .venv/bin/activate
       python -m zasbiz.voice                 # push-to-talk
       python -m zasbiz.voice --use-wake-word # 'hey jarvis'

  7. (Optional) Desktop UI if you have a screen attached:
       python -m zasbiz.ui

Logs:
  $WORKDIR/logs/zasbiz_autonomy.log
  $WORKDIR/logs/zasbiz_voice.log
  journalctl --user -u zasbiz-autonomy -f

Have fun, Sir.
==============================================================
EOF
