# Voice Keyboard

Push-to-talk dictation for Hyprland. Hold **Right Alt**, speak, release: cleaned-up text appears in the focused window (kitty, Firefox, Electron, XWayland, anything).

- Speech-to-text: faster-whisper `large-v3-turbo` on the GPU, English, fully local. Falls back to `small.en` on the CPU.
- Cleanup: rule-based filler/stutter/repeat removal (always on), then optional AI polish with a local Ollama model, with guards that reject rewording.
- Typing: clipboard paste with the right shortcut per app (Ctrl+Shift+V in terminals), clipboard restored afterwards; `wtype` per app as an alternative.

See [PLAN.md](PLAN.md) for the design.

## Install

```sh
sudo pacman -S wtype ollama-cuda        # wtype optional; ollama only for AI polish
./install.sh                             # venv, `vk`, systemd service, Hyprland binds (Right Alt)
```

`install.sh` needs `uv` (`sudo pacman -S uv`, or the standalone installer into `~/.local/bin`). It:

1. creates `.venv` with Python 3.12 (`uv sync`),
2. links `~/.local/bin/vk`,
3. writes `~/.config/voice-keyboard/config.toml` if missing,
4. installs and starts `~/.config/systemd/user/voice-keyboard.service`,
5. backs up `~/.config/hypr/config/binds.lua` to `binds.lua.bak-voicekbd` once, appends the block from `packaging/hypr-binds.lua` between `-- >>> voice-keyboard` / `-- <<< voice-keyboard` markers, reloads Hyprland and undoes the change if Hyprland reports config errors.

The first start downloads the speech model (about 1.6 GB) to `~/.cache/huggingface`. Watch it with `journalctl --user -u voice-keyboard -f`.

### AI polish (optional)

```sh
sudo systemctl enable --now ollama
ollama pull qwen3:4b
vk reload
```

If Ollama is down or slow (over 1.5 s), the rule-cleaned text is typed instead. Polish is skipped for 3 words or fewer and in kitty/Alacritty, where exact wording matters.

## Use

| Action | Keys |
|---|---|
| Dictate | hold **Right Alt**, speak, release |
| Hands-free | **Super+Shift+D** to start, again to finish |
| Cancel | press any other key while holding Right Alt; **Escape** in hands-free mode |

Taps shorter than 250 ms are ignored, and Right Alt combinations cancel the take, so normal shortcuts keep working. A start tone and a "● Recording" notification appear once a hold passes 250 ms.

```
vk status        daemon state, model/device, AI polish, last timings
vk last          type the previous dictation again
vk reload        re-read the config
vk file x.wav    run the pipeline on a WAV without typing (--raw skips AI polish)
vk devices       list microphones
```

## Config

`~/.config/voice-keyboard/config.toml`; every key is optional. Main options:

```toml
[hotkey]
min_hold_ms = 250

[audio]
device = "default"            # name or index from `vk devices`
sounds = true
save_wav = false              # keep last take at ~/.local/state/voice-keyboard/last.wav

[stt]
vocabulary = ["Hyprland", "CachyOS", "Noctalia"]   # spelling hints

[cleanup]
keep_repeats = ["very", "no", "bye", "so"]          # emphasis that isn't collapsed

[cleanup.llm]
enabled = true
model = "qwen3:4b"
timeout_ms = 1500
skip_classes = ["kitty", "Alacritty"]

[inject]
method = "paste"              # paste | wtype
restore_clipboard = true
restore_delay_ms = 300

[inject.apps]                 # window class (hyprctl activewindow) -> paste | wtype | none
"org.keepassxc.KeePassXC" = "none"
```

Speech-model settings (`[stt]`) take effect after `systemctl --user restart voice-keyboard`; everything else after `vk reload`. All defaults are in `src/voice_keyboard/config.py`.

## Troubleshooting

| Symptom | Check |
|---|---|
| Nothing happens on Right Alt | `vk status` (daemon running?), `hyprctl configerrors`, `grep voice-keyboard ~/.config/hypr/config/binds.lua` |
| "Using CPU" notification | GPU model failed: `journalctl --user -u voice-keyboard`, `nvidia-smi`. Restart the service once the GPU is free |
| Text doesn't appear in one app | Find its class with `hyprctl activewindow`, then set `[inject.apps] "<class>" = "wtype"` and `vk reload`. The text is also left on the clipboard when pasting fails |
| Clipboard lost rich text | `wl-copy` can only restore one format; images and plain text are kept, HTML is kept only when it was the only format |
| Words cut off at the start | Raise `[audio] preroll_ms` |
| Hallucinated "Thank you." | Add the phrase to `[stt] blocklist` |
| AI polish never applies | `vk status` → `llm.ready`; `ollama list`; the log says "polish rejected" when the guard discards a rewrite |
| Mic replugged | The stream reopens by itself within a few seconds; `vk reload` forces it |

Logs: `journalctl --user -u voice-keyboard` and `~/.local/state/voice-keyboard/log` (dictated text is logged only with `VK_DEBUG=1`). History of the last 100 dictations: `~/.local/state/voice-keyboard/history.jsonl` (mode 600; turn off with `[feedback] history = false`).

## Tests

```sh
uv run pytest                     # rule cleanup (60+ cases) and AI-polish guards
```

## Uninstall

```sh
./install.sh --uninstall          # service, `vk` link, Hyprland bind block
rm -rf ~/.config/voice-keyboard ~/.local/state/voice-keyboard ~/.cache/voice-keyboard
rm -rf ~/.cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo
ollama rm qwen3:4b; sudo pacman -R wtype ollama-cuda
```
