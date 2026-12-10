# Voice Keyboard: Plan

Push-to-talk dictation for CachyOS + Hyprland. Hold **Right Alt**, speak, release, and cleaned-up text appears in whatever window is focused: kitty, Firefox, Electron apps, XWayland apps, anything.

Status (2026-12-10): **built and installed; manual tests and AI polish pending.**
- Done: steps 0–6 and 9. The daemon runs as a systemd user service, the Right Alt binds are in `binds.lua`, 82 unit tests pass, and the GPU transcription and kitty paste were verified.
- Pending: `sudo pacman -S wtype ollama-cuda` (needs a password), step 7 (choosing the Ollama model), and the step 8 manual tests with a real keyboard and mic.
- Latency: an 11 s clip takes about 3.0 s on **battery** (the GPU is capped at about 4 W; `small.en` still takes 1.2 s). The 700 ms target still has to be measured on AC power.
- Hyprland 0.57 `hyprctl dispatch` takes Lua: `hl.dsp.send_shortcut({ mods = "CTRL", key = "V", window = "address:0x…" })`. The paste only works on the **focused** window (Wayland clipboard rule).

---

## 1. Decisions (made 2026-12-10)

| Topic | Decision |
|---|---|
| Language | **English only.** The speech model is set to `language="en"` instead of auto-detecting. |
| Push-to-talk key | **Right Alt** (hold to talk, release to finish) |
| Speech-to-text | faster-whisper `large-v3-turbo` on the GPU, running locally |
| Smart cleanup | Rules always run, plus **AI polish with a local model through Ollama** (offline and private) |
| Typing into the app | Paste with per-app shortcuts by default; `wtype` typing as the alternative, chosen per app |
| Runs as | A daemon started by systemd for your user session, plus a small `vk` command |

## 2. Target system (checked)

| Thing | Value | What it means |
|---|---|---|
| OS / kernel | CachyOS, 7.3.7-cachyos | Packages come from pacman |
| Desktop | **Hyprland 0.57.2, Wayland, Lua config** (`~/.config/hypr/config/binds.lua`, `hl.bind(...)`) | X11 tools like xdotool won't work; the hotkey goes into Hyprland's binds |
| Shell / bar | Noctalia (`noctalia msg ...`) | Possible place for a recording indicator |
| Terminal | kitty (alacritty also installed) | Terminals paste with **Ctrl+Shift+V** |
| Browser | Firefox 161 | Pastes with Ctrl+V |
| GPU | RTX 3050 Laptop 6 GB, driver 620.85 (plus Intel integrated) | Enough memory for the speech model and the cleanup model together (about 4.5 GB) |
| CPU / RAM | i5-13420H (12 threads), 30 GB | Can run on the CPU if the GPU fails |
| Audio | PipeWire 1.6.12 + WirePlumber, built-in laptop mic | Recording goes through PipeWire's normal interface |
| Keyboard layouts | `us,ara`, switched with `grp:lalt_lshift_toggle` | **Tools that send physical key presses (like ydotool) type the wrong characters when Arabic is active, so they're not used** |
| Python | 3.14 (system) | The speech engine has no 3.14 build yet, so the project uses its own **Python 3.12 environment through `uv`** |
| Already installed | `wl-copy`/`wl-paste`, `notify-send`, `hyprctl`, `pw-record`, gcc, cargo | |
| Missing | `uv`, `wtype`, `ollama` | Installed in step 0 |

## 3. How it works

```
 Hold Right Alt ──► Hyprland bind ──► `vk start` ─┐
                                                   ▼
          ┌─────────── voice-keyboard daemon (systemd user service) ────────────┐
          │ Recording: mic stream always open, last 300 ms kept in a buffer     │
          │   so the first word is never cut off                                │
          │ Start: buffered audio + new audio go into the recording,            │
          │   start sound plays, indicator turns on                             │
 Release ─► `vk stop` ─► Stop: recording ends, silence trimmed from both ends  │
          │ Speech-to-text: faster-whisper large-v3-turbo, GPU, English         │
          │ Cleanup A: rule-based filler and stutter removal                    │
          │ Cleanup B: AI polish with the Ollama model, 1.5 s limit,            │
          │   falls back to the Cleanup A text                                  │
          │ Typing: paste or wtype into the focused window                      │
          └─────────────────────────────────────────────────────────────────────┘
```

The `vk` command talks to the daemon through a Unix socket at `$XDG_RUNTIME_DIR/voice-keyboard.sock`, sending one line of JSON per command.

### 3.1 Hotkey (push-to-talk)
- Right Alt gets a press bind that runs `vk start` and a release bind that runs `vk stop`. Hyprland handles both, so they work in every app.
- **The bind doesn't block the key:** Right Alt still works normally with other keys (RCtrl+C and so on). Holds shorter than **250 ms** are thrown away, so normal shortcut use never starts a dictation by mistake.
- If the user presses a different key while holding Right Alt (for example RCtrl+C), the daemon cancels the recording. Detecting this needs a Hyprland feature; checked in step 1.
- A second bind, `SUPER + Right Alt` (exact key to be decided), toggles recording on and off for long dictation.
- **Fallback** if Hyprland's Lua binds can't fire on key release: a small listener that reads the keyboard device directly with `python-evdev`. That requires adding the user to the `input` group.
- `vk cancel` stops a recording without typing anything (bound to Escape while recording, if that's possible).

### 3.2 Recording
- Uses `sounddevice` through PipeWire, 16 kHz, mono, float32. The stream opens once when the daemon starts and stays open.
- A ring buffer keeps the last 300 ms before the key press, so the first syllable is included.
- Recordings stop automatically at 5 minutes.
- Start and stop sounds are short built-in tones and can be turned off.
- Silence at both ends is trimmed with Silero VAD (included with faster-whisper) before transcription.
- If the mic disconnects or the default input changes, the stream reopens with retries. The mic device can be set in the config.

### 3.3 Speech-to-text
- `faster-whisper`, model `large-v3-turbo`, `device="cuda"`, `compute_type="int8_float16"`. About 1.6 GB of GPU memory, about 0.3 s per 10 s of speech.
- Settings: `language="en"`, `vad_filter=True`, `beam_size=5`, `condition_on_previous_text=False`.
- **Custom vocabulary** in the config (names and technical terms such as "Hyprland", "CachyOS") is passed to the model as a prompt to help spelling.
- **Filtering invented text:** output from clips with almost no speech is dropped, and so are known phrases Whisper invents on silence ("Thank you.", "Thanks for watching.", "you").
- The model loads and is warmed up once when the daemon starts, so the first dictation isn't slow.
- CUDA libraries come from Python packages (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`) and are added to the library path when the daemon starts. No system CUDA install is needed.
- If the GPU fails, the daemon switches to the CPU with `small.en` int8 and shows a notification.

### 3.4 Smart cleanup

**Layer A: rules** (`cleanup/rules.py`). Always on, takes under a millisecond, works offline.
- Fillers removed: `um, umm, uh, uhh, er, erm, ah, hmm, mm, mhm, uh-huh` (in filler use), with any comma attached to them.
- Phrases removed only where they're clearly fillers: `you know`, `I mean`, `like` (only when surrounded by commas or pauses, or at the start of a sentence). Kept when they're real words: "I like it", "you know the answer".
- Stutters: "I I I think" → "I think", "th- the" → "the".
- Repeated phrases: "we should we should go" → "we should go" (repeats of 1–4 words in a row).
- Kept on purpose: emphasis ("very very", "no no no", "bye bye"), configurable.
- Clean-up afterwards: extra spaces, empty commas, spaces before punctuation, first letter capitalised.
- Tests: `tests/test_rules.py` with 50+ input/expected-output examples, including cases where real words must survive.

**Layer B: AI polish** (`cleanup/llm.py`). Can be turned off.
- Calls the Ollama HTTP API at `localhost:11434`. The model is a small instruct model of about 3–4B parameters, chosen in step 7 by comparing quality and speed (candidates: qwen3 4B, llama3.2 3B, gemma3 4B), Q4 quantisation, about 2.5 GB of GPU memory.
- What it does: apply self-corrections ("Tuesday, no, Wednesday" → "Wednesday"), fix punctuation and capitalisation, remove leftover fillers.
- **It must not:** reword, summarise, answer questions found in the text, add content, or change technical terms. The prompt includes examples and asks for the cleaned text only. If the output is longer than 1.3× the input, or changes too many words compared with Layer A, it's discarded.
- 1.5 s limit; if it fails or times out, the Layer A text is used.
- `keep_alive` is set so the model stays loaded; it's warmed up when the daemon starts.
- Skipped for very short text (3 words or fewer) and in terminals (configurable), where exact wording matters.

### 3.5 Typing into the app (the part that makes it work everywhere)

`inject/` has two methods, chosen per app from the focused window's class (`hyprctl activewindow -j`).

**Paste (default)**
1. Save the current clipboard (all formats, using `wl-paste --list-types`).
2. Put the text on the clipboard with `wl-copy`, marked so clipboard managers can skip it.
3. Send the paste shortcut through Hyprland (`hyprctl dispatch sendshortcut`) to the focused window:
   - terminals (`kitty`, `Alacritty`, `foot`, `com.mitchellh.ghostty`, `org.wezfurlong.wezterm`, `konsole`) get `CTRL SHIFT, V`;
   - everything else gets `CTRL, V`.
4. Wait about 150 ms, then put the saved clipboard back.

This handles any Unicode text, either keyboard layout, Firefox, Electron and XWayland apps, and puts long text in instantly.

**wtype**
- Types each character directly through Wayland. Works for apps that block pasting or where a paste would change the clipboard.
- Typing speed can be set; there's a short delay before typing so Right Alt is fully released first.

**Details for both**
- **Right Alt still held when typing:** before typing, check that no modifier key is held (from `hyprctl devices` or the release event), otherwise Ctrl+text would trigger shortcuts.
- Adds a space before the text if the previous dictation was within 10 s and went to the same window. Optional trailing space.
- Per-app rules in the config, for example `[inject.apps] "org.keepassxc.KeePassXC" = "none"` to never type into the password manager.

### 3.6 Feedback and commands
- Indicator: a Noctalia bar indicator if its `msg` API supports one (checked in step 6); otherwise a notification via `notify-send` that replaces itself ("● Recording", then "… Transcribing", then removed).
- Errors (no mic, GPU failure, Ollama down) show as critical notifications that say how to fix them.
- `vk` commands: `start | stop | toggle | cancel | status | last` (`last` types the previous result again) and `reload` (reloads the config).
- Logs: `journalctl --user -u voice-keyboard` plus `~/.local/state/voice-keyboard/log`. An optional history file keeps the last 100 dictations with raw text, cleaned text and timings.

## 4. Config: `~/.config/voice-keyboard/config.toml`

```toml
[hotkey]
min_hold_ms = 250

[audio]
device = "default"
preroll_ms = 300
max_seconds = 300
sounds = true

[stt]
model = "large-v3-turbo"
device = "cuda"            # falls back to cpu automatically
compute_type = "int8_float16"
language = "en"
vocabulary = ["Hyprland", "CachyOS", "Noctalia"]

[cleanup]
rules = true
keep_repeats = ["very", "no", "bye", "so"]

[cleanup.llm]
enabled = true
model = "qwen3:4b"        # final choice made in step 7
timeout_ms = 1500
skip_classes = ["kitty", "Alacritty"]

[inject]
method = "paste"          # paste | wtype
restore_clipboard = true
smart_space = true

[inject.apps]
"kitty" = "paste"
"org.keepassxc.KeePassXC" = "none"
```

## 5. Project layout

```
voice-keyboard/
├── PLAN.md
├── README.md
├── pyproject.toml            # uv, Python 3.12
├── src/voice_keyboard/
│   ├── daemon.py             # socket server, the record → transcribe → clean → type sequence
│   ├── cli.py                # the `vk` command
│   ├── audio.py              # mic stream, 300 ms buffer, sounds
│   ├── stt.py                # faster-whisper wrapper, CUDA setup, invented-text filter
│   ├── cleanup/rules.py
│   ├── cleanup/llm.py
│   ├── inject/{paste,wtype,hypr}.py
│   ├── feedback.py           # notifications / Noctalia indicator
│   └── config.py
├── tests/
│   ├── test_rules.py
│   ├── test_llm_guard.py
│   └── audio/                # short sample recordings for end-to-end tests
├── packaging/
│   ├── voice-keyboard.service
│   └── hypr-binds.lua        # block added to binds.lua
└── install.sh
```

## 6. System changes (all reversible)

| Change | How it's undone |
|---|---|
| `pacman -S uv wtype ollama-cuda` (needs sudo) | `pacman -R` |
| Download the speech model to `~/.cache/huggingface` (about 1.6 GB) | delete the folder |
| `ollama pull <model>` (about 2.5 GB), `systemctl --user enable --now ollama` (or the system service) | `ollama rm`, disable the service |
| Back up `~/.config/hypr/config/binds.lua` to `binds.lua.bak-voicekbd`, then add a block between `-- >>> voice-keyboard` and `-- <<< voice-keyboard` markers | `install.sh --uninstall` removes the block |
| `~/.config/systemd/user/voice-keyboard.service` (enabled) | `install.sh --uninstall` |
| `~/.local/bin/vk` (link into the project's Python environment) | `install.sh --uninstall` |
| **Only if the fallback is needed:** add the user to the `input` group | `gpasswd -d` |

## 7. Build steps (each is tested before moving on)

**Step 0: Set up.** `git init`, install packages, create the Python 3.12 environment with `uv`, and confirm faster-whisper can see the GPU.

**Step 1: Prototype checks, to find problems early.**
- [ ] Hyprland Lua: work out how to declare press and release binds on Right Alt, and confirm both fire and Right Alt combinations still work.
- [ ] Paste through `hyprctl dispatch sendshortcut`: test kitty (shell prompt, vim insert mode), Firefox (address bar, a page text field, a contenteditable editor) and one Electron/XWayland app.
- [ ] Do the same with `wtype`, with the **ara** layout active as well as us.
- [ ] Clipboard save and restore keeps images and rich text.
- Outcome: the default typing method and the list of per-app rules.

**Step 2: Daemon, `vk` command, recording.** Socket commands, 300 ms buffer, minimum hold length, sounds, saving the recording to WAV for debugging.

**Step 3: Speech-to-text.** Load and warm up the model; measure the delay. **Target: under 700 ms from release to text for a 10 s clip, without AI polish.** Add the invented-text filter and the CPU fallback.

**Step 4: Rule-based cleanup** plus `test_rules.py` (all tests passing).

**Step 5: Typing layer.** Paste and wtype methods, per-app rules, modifier-key check, automatic spacing.

**Step 6: Integration.** Hyprland binds through `install.sh`, systemd service, notifications or Noctalia indicator. Test after a reboot.

**Step 7: AI polish.** Install Ollama, compare 2–3 models on 30 sample transcripts (quality, delay, GPU memory), choose one, add the guard and timeout. **Target: under 1.2 s from release to text with polish on.**

**Step 8: Full test pass.**
- [ ] kitty: shell prompt, vim, a running TUI
- [ ] Firefox: address bar, Google Docs or another contenteditable editor, a chat app
- [ ] An Electron app (VS Code or similar) and an XWayland app
- [ ] Quick Right Alt taps and RCtrl+C don't start a dictation
- [ ] 60 s dictation; 5-minute automatic stop
- [ ] Ara layout active while dictating
- [ ] Suspend/resume and mic unplug/replug, then dictation works again
- [ ] Ollama stopped: rule-cleaned text still comes through
- [ ] GPU unavailable: CPU fallback works
- [ ] Clipboard content survives a dictation

**Step 9: Docs.** README covering install, config, troubleshooting and uninstall.

## 8. Risks

| Risk | What's done about it |
|---|---|
| Hyprland Lua release binds behave differently than expected | Checked first in step 1; the direct keyboard listener is the fallback |
| Right Alt still held while typing | Wait for release and check modifiers before typing |
| An app ignores `sendshortcut` | Per-app rule switching it to wtype |
| Clipboard manager records dictated text | Mark the text as sensitive/skip; restore the old clipboard |
| Whisper invents text on silence | VAD, minimum hold, minimum speech length, blocklist of known phrases |
| AI polish rewrites meaning | Strict prompt, output length and similarity checks, falls back to rules; off in terminals |
| Running out of GPU memory (6 GB shared with games and the desktop) | int8 models; CPU fallback; Ollama can run on the CPU if needed |
| Python 3.14 incompatibility | Separate Python 3.12 environment managed by `uv` |
| CUDA library paths | NVIDIA Python packages, library path set when the daemon starts |

## 9. Out of scope for now
- Voice commands ("new line", "delete that"); could be added later
- Streaming text while still speaking
- Languages other than English
- GUI settings window
