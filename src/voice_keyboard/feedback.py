"""User feedback: a self-replacing desktop notification as the recording indicator."""

from __future__ import annotations

import logging
import subprocess

log = logging.getLogger(__name__)

APP = "Voice Keyboard"


class Feedback:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._id: str | None = None

    def _send(self, summary: str, body: str = "", urgency: str = "low", timeout_ms: int = 0,
              icon: str = "audio-input-microphone", replace: bool = True) -> None:
        cmd = ["notify-send", "--app-name", APP, "--urgency", urgency, "--icon", icon,
               "--print-id", "--hint", "string:x-canonical-private-synchronous:voice-keyboard",
               "--hint", "string:synchronous:voice-keyboard"]
        if timeout_ms:
            cmd += ["--expire-time", str(timeout_ms)]
        if replace and self._id:
            cmd += ["--replace-id", self._id]
        cmd += [summary, body] if body else [summary]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=2).stdout.strip()
            if replace and out.isdigit():
                self._id = out
        except (subprocess.SubprocessError, OSError):
            log.debug("notify-send failed", exc_info=True)

    def recording(self, toggle: bool = False) -> None:
        if self.enabled:
            self._send("● Recording", "Press the toggle key again to finish" if toggle else "Release Right Alt to finish")

    def transcribing(self) -> None:
        if self.enabled:
            self._send("… Transcribing")

    def clear(self) -> None:
        if self._id:
            # Replace with a notification that expires almost immediately.
            self._send("✓ Done", timeout_ms=1)
            self._id = None

    def info(self, summary: str, body: str = "") -> None:
        if self.enabled:
            self._send(summary, body, timeout_ms=3000, replace=True)
            self._id = None

    def error(self, summary: str, body: str = "") -> None:
        self._id = None
        self._send(summary, body, urgency="critical", icon="dialog-error", replace=False)
