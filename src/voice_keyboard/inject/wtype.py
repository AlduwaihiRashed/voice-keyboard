"""Direct typing through the Wayland virtual-keyboard protocol (wtype)."""

from __future__ import annotations

import shutil
import subprocess


def available() -> bool:
    return shutil.which("wtype") is not None


def type_text(text: str, delay_ms: int = 0) -> bool:
    if not available():
        raise FileNotFoundError("wtype is not installed (sudo pacman -S wtype)")
    cmd = ["wtype"]
    if delay_ms:
        cmd += ["-d", str(delay_ms)]
    cmd += ["--", text]
    return subprocess.run(cmd, timeout=max(10, len(text) * (delay_ms + 5) / 1000 + 5)).returncode == 0
