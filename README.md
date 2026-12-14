# Voice Keyboard

Local push-to-talk dictation for Hyprland. Hold **Right Alt**, speak, release: cleaned-up text appears in the focused window, whether that's a terminal, a browser, an Electron app or an XWayland one.

```
you say:    "um, let's meet on tuesday, no, wednesday at 3"
you get:    Let's meet on Wednesday at 3.
```

The example uses the optional AI polish. Without it, fillers, stutters and accidental repeats are still removed.

- **Private:** speech recognition and cleanup run on your machine.
- **Speech-to-text:** [faster-whisper](https://github.com/SYSTRAN/faster-whisper), `large-v3-turbo` on an NVIDIA GPU or `small.en` on the CPU.
- **Cleanup:** fast rules, then optionally a local [Ollama](https://ollama.com) model, with a guard that rejects rewording.
- **Typing:** pastes with the right shortcut per app and restores your clipboard; `wtype` as an alternative.

English only by default, and the filler cleanup only understands English.

## Requirements

- Linux with **Hyprland using a Lua config** (`hyprland.lua`; tested on 0.57.2). `hyprland.conf` and other compositors are not supported.
- PipeWire, `wl-clipboard`, libnotify with a notification daemon, PortAudio
- [`uv`](https://docs.astral.sh/uv/) (it fetches the right Python for you)
- Optional: an NVIDIA GPU with a working driver (much faster; without one it runs on the CPU), `wtype`, Ollama

Developed on CachyOS with an RTX 3050 (6 GB). Other distributions should work but are untested.

```sh
# Arch and derivatives
sudo pacman -S uv pipewire wl-clipboard libnotify portaudio
sudo pacman -S wtype ollama          # optional; use ollama-cuda for NVIDIA
```

On other distributions install the same packages with your package manager.

## Install

```sh
git clone https://github.com/AlduwaihiRashed/voice-keyboard.git
cd voice-keyboard
./install.sh
```

The service runs from this folder, so keep it where it is (re-run `./install.sh` if you move it). To update: `git pull && ./install.sh`.

The installer sets up the Python environment, links `~/.local/bin/vk`, writes a default config, installs a systemd user service, and appends the binds from `packaging/hypr-binds.lua` to `~/.config/hypr/config/binds.lua`, or to `hyprland.lua` if that doesn't exist (backed up first; removed again if Hyprland reports errors). Use `HYPR_BINDS=/path/to/file.lua ./install.sh` for another file, and pass the same variable when uninstalling.

The first start downloads the speech model (up to 1.6 GB) to `~/.cache/huggingface`. Watch it with `journalctl --user -u voice-keyboard -f`. After that, dictation works offline.

### A different talk key

Right Alt is AltGr on many European layouts. To use another key, find its keycode with `wev` (the `key:` number) and run:

```sh
PTT_KEYCODE=105 ./install.sh     # 105 = Right Ctrl
```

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

## AI polish (optional)

The rules can't apply self-corrections ("Tuesday, no, Wednesday"). A small local model can:

```sh
sudo systemctl enable --now ollama
ollama pull gemma4:e2b               # about 4.6 GB
vk reload
```

If Ollama is down or slow (over 1.5 s), the rule-cleaned text is typed instead. Polish is skipped for 3 words or fewer and in terminals, where exact wording matters.

`gemma4:e2b` is the default. These are the results on an RTX 3050 6 GB laptop on AC power, over 40 short typed sentences (Ollama 0.40.22), so treat them as a rough guide:

| Model | Correct | Typical time | System RAM |
|---|---|---|---|
| `gemma4:e2b` (default) | 31/40 | 0.6 s | 4.0 GB |
| `gemma4:e4b` | 35/40 | 1.4 s | 6.2 GB |
| `qwen3.5:2b` | 29/40 | 1.0 s | 2.1 GB |

All three used about 2 GB of GPU memory there, on top of about 1.2 GB for speech recognition. Short on RAM? Try `qwen3.5:2b`. For `gemma4:e4b`, raise `timeout_ms` to `2500` so longer sentences aren't dropped. To switch, set `model` under `[cleanup.llm]`, pull it and run `vk reload`.

## Configuration

`~/.config/voice-keyboard/config.toml`; every key is optional. Main options:

```toml
[hotkey]
min_hold_ms = 250

[audio]
device = "default"            # name or index from `vk devices`
sounds = true
save_wav = false              # keep last take at ~/.local/state/voice-keyboard/last.wav

[stt]
device = "auto"               # auto | cuda | cpu
vocabulary = ["Hyprland", "PostgreSQL"]   # spelling hints

[cleanup]
keep_repeats = ["very", "no", "bye", "so"]          # emphasis that isn't collapsed

[cleanup.llm]
enabled = true
model = "gemma4:e2b"
timeout_ms = 1500
skip_classes = ["kitty", "foot"]   # never polish in these (default: common terminals)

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
| Nothing happens on Right Alt | `vk status` (daemon running?), `hyprctl configerrors`, `grep -r voice-keyboard ~/.config/hypr` |
| Slow transcription | `vk status` shows the device. On a CPU, try `cpu_model = "base.en"` under `[stt]` |
| Daemon not running after login | `systemctl --user status voice-keyboard`; `./install.sh` again restarts it |
| "Using CPU" notification | GPU model failed: `journalctl --user -u voice-keyboard`, `nvidia-smi`. Restart the service once the GPU is free |
| Text doesn't appear in one app | Find its class with `hyprctl activewindow`, then set `[inject.apps] "<class>" = "wtype"` and `vk reload`. The text is also left on the clipboard when pasting fails |
| Clipboard lost rich text | `wl-copy` can only restore one format; images and plain text are kept, HTML is kept only when it was the only format |
| Words cut off at the start | Raise `[audio] preroll_ms` |
| Hallucinated "Thank you." | Add the phrase to `[stt] blocklist` |
| AI polish never applies | `vk status` → `llm.ready`; `ollama list`; the log says "polish rejected" when the guard discards a rewrite, and `failed: TimeoutError` in `history.jsonl` means the model is too slow |
| Mic replugged | The stream reopens by itself within a few seconds; `vk reload` forces it |

Logs: `journalctl --user -u voice-keyboard` and `~/.local/state/voice-keyboard/log` (dictated text is logged only with `VK_DEBUG=1`).

## Privacy

Audio and text stay on your machine. The network is only needed to download packages and models. The last 100 dictations are kept in `~/.local/state/voice-keyboard/history.jsonl` (readable only by you); turn that off with `history = false` under `[feedback]`.

## Uninstall

```sh
./install.sh --uninstall          # service, `vk` link, Hyprland bind block
rm -rf ~/.config/voice-keyboard ~/.local/state/voice-keyboard ~/.cache/voice-keyboard
rm -rf ~/.cache/huggingface/hub/models--*faster-whisper*
ollama rm gemma4:e2b
```

The last two commands also affect other programs that use the same models.

## Development

```sh
uv run pytest                     # add VK_E2E=1 to also run the speech-model tests
```

Issues and pull requests are welcome, especially reports from other distributions and hardware.

## License

[MIT](LICENSE)
