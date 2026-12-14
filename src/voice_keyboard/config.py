"""Configuration: defaults merged with ~/.config/voice-keyboard/config.toml."""

from __future__ import annotations

import copy
import os
import tomllib
from pathlib import Path
from typing import Any

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "voice-keyboard"
CONFIG_PATH = CONFIG_DIR / "config.toml"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "voice-keyboard"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "voice-keyboard"
SOCKET_PATH = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "voice-keyboard.sock"

DEFAULTS: dict[str, Any] = {
    "hotkey": {
        "min_hold_ms": 250,
    },
    "audio": {
        "device": "default",
        "preroll_ms": 300,
        "max_seconds": 300,
        "sounds": True,
        "save_wav": False,  # keep the last recording in the state dir for debugging
    },
    "stt": {
        "model": "large-v3-turbo",
        "device": "auto",  # auto | cuda | cpu
        "compute_type": "int8_float16",
        "cpu_model": "small.en",
        "cpu_compute_type": "int8",
        "language": "en",
        "beam_size": 5,
        "vocabulary": ["Hyprland"],
        "min_speech_ms": 300,
        "no_speech_threshold": 0.6,
        "blocklist": [
            "thank you.",
            "thank you",
            "thanks for watching.",
            "thanks for watching!",
            "thank you for watching.",
            "you",
            "bye.",
            "please subscribe.",
            "subtitles by the amara.org community",
        ],
    },
    "cleanup": {
        "rules": True,
        "keep_repeats": ["very", "no", "bye", "so"],
        "llm": {
            "enabled": True,
            "url": "http://localhost:11434",
            "model": "gemma4:e2b",
            "timeout_ms": 1500,
            "min_words": 4,
            "keep_alive": "60m",
            "skip_classes": ["kitty", "Alacritty", "foot", "footclient", "com.mitchellh.ghostty",
                             "org.wezfurlong.wezterm", "org.kde.konsole", "konsole", "xterm"],
            "max_length_ratio": 1.3,
            "min_similarity": 0.6,
        },
    },
    "inject": {
        "method": "paste",
        "restore_clipboard": True,
        "restore_delay_ms": 300,
        "smart_space": True,
        "smart_space_window_s": 10,
        "trailing_space": False,
        "wtype_delay_ms": 0,
        "terminal_classes": [
            "kitty",
            "Alacritty",
            "foot",
            "footclient",
            "com.mitchellh.ghostty",
            "org.wezfurlong.wezterm",
            "org.kde.konsole",
            "konsole",
            "xterm",
        ],
        "apps": {
            "org.keepassxc.KeePassXC": "none",
        },
    },
    "feedback": {
        "notifications": True,
        "history": True,
        "history_size": 100,
    },
}

EXAMPLE = """\
# voice-keyboard configuration. Every key is optional; defaults are shown.
# Apply changes with: vk reload

[hotkey]
min_hold_ms = 250            # shorter push-to-talk taps are ignored

[audio]
device = "default"           # or a device name/index from: vk devices
preroll_ms = 300
max_seconds = 300
sounds = true
save_wav = false             # keep last recording at ~/.local/state/voice-keyboard/last.wav

[stt]
model = "large-v3-turbo"
device = "auto"              # auto | cuda | cpu (cuda falls back to cpu)
compute_type = "int8_float16"
language = "en"
vocabulary = ["Hyprland"]     # names and terms you want spelled right

[cleanup]
rules = true
keep_repeats = ["very", "no", "bye", "so"]

[cleanup.llm]
enabled = true
model = "gemma4:e2b"
timeout_ms = 1500
# skip_classes = [...]       # window classes never polished (default: common terminals)

[inject]
method = "paste"             # paste | wtype
restore_clipboard = true
smart_space = true

[inject.apps]                # per window class: paste | wtype | none
"org.keepassxc.KeePassXC" = "none"
"""


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load(path: Path = CONFIG_PATH) -> dict[str, Any]:
    if path.exists():
        with path.open("rb") as f:
            return _merge(DEFAULTS, tomllib.load(f))
    return copy.deepcopy(DEFAULTS)


def write_example(path: Path = CONFIG_PATH) -> bool:
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(EXAMPLE)
    return True
