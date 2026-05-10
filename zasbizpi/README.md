# Zasbiz on Raspberry Pi

This folder turns a Raspberry Pi into a JARVIS-grade personal AI device. Same
35-tool Zasbiz from your PC, packaged for headless Linux + always-on operation.

## Hardware shopping list (~$80–$100)

| Part | Why | ~Cost |
|---|---|---|
| Raspberry Pi 4B (4GB) or Pi 5 | Brain | $45–$80 |
| 32GB+ microSD card (A2 rated) | OS + models + memory DB | $8 |
| USB microphone (Blue Snowball, FIFINE K669, or any USB lav) | STT input — avoid Bluetooth, audio compression breaks the wake model | $15–$50 |
| 3.5mm or USB speaker (or Bluetooth speaker) | TTS output | $10–$30 |
| Power supply (5V 3A USB-C for Pi 4 / 5V 5A for Pi 5) | Always-on | $10 |
| Case with passive cooling | Don't thermal-throttle | $10 |
| *(Optional)* 3.5" or 5" touchscreen | Visual feedback / chat UI | $30–$60 |

The mic is the most important purchase. A clean USB mic outperforms anything Bluetooth for wake-word detection.

## OS setup

1. Flash **Raspberry Pi OS Bookworm (64-bit) — full desktop or lite** to your microSD using Raspberry Pi Imager.
2. In Imager, set hostname (`zasbiz`), enable SSH, and pre-configure your user + WiFi.
3. Boot the Pi, SSH in or open a terminal.

## Install Zasbiz

```bash
# Copy this folder to the Pi (from your laptop):
#   scp -r zasbizpi/ pi@zasbiz.local:~/zasbiz
# OR clone if you've put the project on git, OR plug the SD card and copy directly.

cd ~/zasbiz
chmod +x setup.sh
bash setup.sh
```

The installer takes 5–15 minutes (apt + pip + Claude Code download + ML models). You'll see six progress steps.

## After setup.sh finishes

1. **Log in to Claude Code** (one time, opens a browser to OAuth):
   ```bash
   claude
   ```
   Use your Max-plan account. After login, type `/status` to confirm.

2. **Verify the MCP server is connected:**
   ```bash
   claude mcp list
   ```
   You should see `zasbiz: ... - Connected`.

3. **Enable the always-on autonomy daemon:**
   ```bash
   systemctl --user enable --now zasbiz-autonomy
   sudo loginctl enable-linger $USER   # so it survives logouts
   systemctl --user status zasbiz-autonomy
   ```

4. **Test it:**
   ```bash
   claude
   # then ask: "what's my system status?"
   ```

## Voice (optional)

For a "speaker puck" build with no screen, add the voice daemon:

```bash
source .venv/bin/activate
python -m zasbiz.voice                  # push-to-talk via Ctrl+Alt+Z (or set ZASBIZ_HOTKEY)
python -m zasbiz.voice --use-wake-word  # always-listening "hey jarvis"
```

For Bengali voice mode:
```bash
ZASBIZ_LANG=bn python -m zasbiz.voice
```

To make voice start automatically at boot, copy the systemd unit pattern from `systemd/zasbiz-autonomy.service`, swap the ExecStart to `python -m zasbiz.voice --use-wake-word`, save it as `~/.config/systemd/user/zasbiz-voice.service`, then `systemctl --user enable --now zasbiz-voice`.

## Desktop UI (optional, only if you attach a screen)

```bash
python -m zasbiz.ui
```

Same window as the Windows version. Modern dark theme, mic button, language toggle.

## Audio config tips

```bash
# List audio devices
arecord -l   # input
aplay -l     # output

# Test mic
arecord -d 5 -f cd test.wav && aplay test.wav

# Set default device — edit ~/.asoundrc or use raspi-config
```

If `python -m zasbiz.voice` complains it can't find an input device, use `arecord -L` to find your USB mic name and set the `default` device in `~/.asoundrc`.

## Logs and debugging

```bash
# Autonomy daemon
journalctl --user -u zasbiz-autonomy -f
tail -f logs/zasbiz_autonomy.log

# Voice daemon (when run manually)
tail -f logs/zasbiz_voice.log

# MCP server (spawned by Claude Code)
tail -f logs/zasbiz_mcp.log
```

## Uninstall

```bash
systemctl --user disable --now zasbiz-autonomy
rm -f ~/.config/systemd/user/zasbiz-autonomy.service
claude mcp remove zasbiz -s user
rm -rf ~/zasbiz   # the install folder
# Optional: rm -f ~/.claude/CLAUDE.md   # if you don't use Claude Code for anything else
```

## Architecture

Same Python package as Windows (`zasbiz/`), with platform conditionals in:

- `zasbiz/notifications.py` — uses `notify-send` (libnotify) on Linux, `winotify` on Windows
- `zasbiz/tools/system_tools.py` — `xdg-open` instead of `os.startfile`
- `zasbiz/tools/process_tools.py` — Linux-specific protected-process list
- `zasbiz/voice/tts.py` — `espeak-ng` offline fallback instead of SAPI

Everything else — Claude Code subprocess bridge, MCP server, scheduler, memory (SQLite + semantic), 35 tools — works identically on both platforms.

## Power tip — boot directly into Zasbiz voice

If you want a true "Echo-style" device that boots straight into voice and never shows a desktop:

1. Use Raspberry Pi OS Lite (no desktop)
2. Set up auto-login to console (`sudo raspi-config` → Boot Options → Console Autologin)
3. The systemd `zasbiz-autonomy` unit handles autonomy
4. Add a second unit `zasbiz-voice.service` with `ExecStart=...python -m zasbiz.voice --use-wake-word`
5. Power on → Pi boots → systemd starts both daemons → say "hey jarvis"

That's the JARVIS-on-your-desk experience.
