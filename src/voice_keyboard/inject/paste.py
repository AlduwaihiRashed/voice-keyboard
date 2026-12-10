"""Clipboard paste injection: save clipboard, copy text, send paste shortcut, restore."""

from __future__ import annotations

import logging
import subprocess
import time

from . import hypr

log = logging.getLogger(__name__)

TEXT_TYPES = ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "STRING", "TEXT")
# wl-copy can only offer one MIME type, so restore the most useful one.
RESTORE_PRIORITY = ("image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp",
                    "text/uri-list", *TEXT_TYPES, "text/html")
MAX_SAVE_BYTES = 64 * 1024 * 1024


class Saved:
    def __init__(self, mime: str | None, data: bytes | None):
        self.mime, self.data = mime, data


def save_clipboard() -> Saved:
    try:
        types = subprocess.run(["wl-paste", "--list-types"], capture_output=True, text=True, timeout=1).stdout.split()
    except (subprocess.SubprocessError, OSError):
        return Saved(None, None)
    if not types:
        return Saved(None, None)
    mime = next((t for t in RESTORE_PRIORITY if t in types), None)
    if mime is None:
        mime = next((t for t in types if "/" in t and not t.startswith(("x-kde", "application/x-qt"))), types[0])
    try:
        data = subprocess.run(["wl-paste", "--no-newline", "--type", mime], capture_output=True, timeout=2).stdout
    except (subprocess.SubprocessError, OSError):
        return Saved(None, None)
    if len(data) > MAX_SAVE_BYTES:
        return Saved(None, None)
    return Saved(mime, data)


def restore_clipboard(saved: Saved) -> None:
    if saved.mime is None:
        subprocess.run(["wl-copy", "--clear"], timeout=2)
        return
    subprocess.run(["wl-copy", "--type", saved.mime], input=saved.data, timeout=2)


def copy_text(text: str) -> None:
    # --sensitive: clipboard managers that honour the hint (cliphist, noctalia) skip it.
    subprocess.run(["wl-copy", "--sensitive", "--type", "text/plain;charset=utf-8"],
                   input=text.encode(), timeout=2, check=True)


def paste(text: str, window: dict, terminal: bool, restore: bool, restore_delay_ms: int) -> bool:
    saved = save_clipboard() if restore else None
    copy_text(text)
    time.sleep(0.02)
    mods = "CTRL SHIFT" if terminal else "CTRL"
    ok = hypr.send_shortcut(mods, "V", window.get("address"))
    if not ok:
        log.warning("send_shortcut failed for %s", window.get("class"))
    if saved is not None:
        time.sleep(restore_delay_ms / 1000)
        try:
            restore_clipboard(saved)
        except (subprocess.SubprocessError, OSError):
            log.exception("clipboard restore failed")
    return ok
