"""Choose an injection method for the focused window and deliver the text."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from . import hypr, paste, wtype

log = logging.getLogger(__name__)


@dataclass
class Result:
    method: str
    window_class: str
    ok: bool
    text: str


class Injector:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self._last: tuple[str, float] | None = None  # (window address, time)

    def method_for(self, window: dict) -> str:
        cls = window.get("class") or window.get("initialClass") or ""
        apps = self.cfg.get("apps", {})
        return apps.get(cls, self.cfg["method"])

    def is_terminal(self, window: dict) -> bool:
        cls = (window.get("class") or "").lower()
        return cls in {c.lower() for c in self.cfg["terminal_classes"]}

    def inject(self, text: str, window: dict | None = None) -> Result:
        window = window or hypr.active_window()
        cls = window.get("class", "")
        method = self.method_for(window)
        if method == "none" or not text:
            return Result("none", cls, True, "")

        addr = window.get("address", "")
        if self.cfg["smart_space"] and self._last and self._last[0] == addr \
                and time.monotonic() - self._last[1] < self.cfg["smart_space_window_s"] \
                and text[:1] not in ",.;:!?)":
            text = " " + text
        if self.cfg["trailing_space"]:
            text += " "

        # Never type while Right Alt (or any modifier) is still physically held.
        if not hypr.wait_modifiers_released(3.0):
            log.warning("modifiers still held after 3s; typing anyway")

        ok = False
        if method not in ("paste", "wtype"):
            log.warning("unknown inject method %r, using paste", method)
            method = "paste"
        if method == "wtype":
            if not wtype.available():
                log.warning("wtype missing, falling back to paste")
                method = "paste"
            else:
                ok = wtype.type_text(text, self.cfg["wtype_delay_ms"])
        if method == "paste":
            ok = paste.paste(text, window, self.is_terminal(window), self.cfg["restore_clipboard"],
                             self.cfg["restore_delay_ms"])
        if ok:
            self._last = (addr, time.monotonic())
        return Result(method, cls, ok, text)
