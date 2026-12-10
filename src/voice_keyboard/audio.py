"""Microphone capture with an always-open stream and a pre-roll ring buffer."""

from __future__ import annotations

import collections
import logging
import subprocess
import threading
import time
import wave
from pathlib import Path

import numpy as np

from .config import CACHE_DIR

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
BLOCK = 480  # 30 ms


class Recorder:
    """Keeps the mic open. ``start()`` begins a take that includes the last
    ``preroll_ms`` of audio; ``stop()`` returns the take as float32 mono 16 kHz."""

    def __init__(self, cfg: dict, on_limit=None, on_error=None):
        self.cfg = cfg
        self.on_limit = on_limit
        self.on_error = on_error
        self._lock = threading.Lock()
        self._preroll: collections.deque[np.ndarray] = collections.deque(
            maxlen=max(1, cfg["preroll_ms"] * SAMPLE_RATE // 1000 // BLOCK)
        )
        self._take: list[np.ndarray] | None = None
        self._take_samples = 0
        self._stream = None
        self._last_block = 0.0
        self._stop = threading.Event()
        self._watchdog = threading.Thread(target=self._watch, name="audio-watchdog", daemon=True)
        self._error_reported = False

    # --- stream lifecycle ---------------------------------------------------
    def open(self) -> None:
        self._open_stream()
        self._watchdog.start()

    def _device(self):
        dev = self.cfg["device"]
        if dev in (None, "", "default"):
            return None
        try:
            return int(dev)
        except (TypeError, ValueError):
            return dev

    def _open_stream(self) -> None:
        import sounddevice as sd

        self._close_stream()
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=BLOCK,
            device=self._device(),
            callback=self._callback,
        )
        self._stream.start()
        self._last_block = time.monotonic()
        log.info("microphone open: %s", self._stream.device)

    def _close_stream(self) -> None:
        if self._stream is not None:
            try:
                self._stream.close(ignore_errors=True)
            except Exception:  # noqa: BLE001
                pass
            self._stream = None

    def _reinit_portaudio(self) -> None:
        # PortAudio caches the device list; re-initialise so a replugged mic is found.
        import sounddevice as sd

        try:
            sd._terminate()
            sd._initialize()
        except Exception:  # noqa: BLE001
            log.debug("portaudio reinit failed", exc_info=True)

    def _watch(self) -> None:
        backoff = 1.0
        while not self._stop.wait(1.0):
            stalled = time.monotonic() - self._last_block > 3.0
            inactive = self._stream is None or not self._stream.active
            if not (stalled or inactive):
                backoff = 1.0
                self._error_reported = False
                continue
            log.warning("microphone stream %s; reopening", "stalled" if stalled else "inactive")
            try:
                self._close_stream()
                self._reinit_portaudio()
                self._open_stream()
                backoff = 1.0
            except Exception as e:  # noqa: BLE001
                log.error("could not reopen microphone: %s", e)
                if not self._error_reported and self.on_error:
                    self._error_reported = True
                    self.on_error(f"Microphone unavailable: {e}")
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 30.0)

    def close(self) -> None:
        self._stop.set()
        self._close_stream()

    def reopen(self) -> None:
        self._reinit_portaudio()
        self._open_stream()

    # --- capture -------------------------------------------------------------
    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ARG002
        self._last_block = time.monotonic()
        block = indata[:, 0].copy()
        hit_limit = False
        with self._lock:
            if self._take is not None:
                self._take.append(block)
                self._take_samples += len(block)
                if self._take_samples >= self.cfg["max_seconds"] * SAMPLE_RATE:
                    hit_limit = True
            else:
                self._preroll.append(block)
        if hit_limit and self.on_limit:
            threading.Thread(target=self.on_limit, daemon=True).start()

    @property
    def recording(self) -> bool:
        return self._take is not None

    def start(self) -> None:
        with self._lock:
            self._take = list(self._preroll)
            self._take_samples = sum(len(b) for b in self._take)
            self._preroll.clear()

    def stop(self) -> np.ndarray:
        with self._lock:
            take, self._take = self._take, None
        if not take:
            return np.zeros(0, dtype=np.float32)
        audio = np.concatenate(take)
        if self.cfg.get("save_wav"):
            from .config import STATE_DIR

            save_wav(STATE_DIR / "last.wav", audio)
        return audio

    def cancel(self) -> None:
        with self._lock:
            self._take = None


def save_wav(path: Path, audio: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        assert w.getsampwidth() == 2, "16-bit PCM expected"
        rate, ch = w.getframerate(), w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    if rate != SAMPLE_RATE:
        n = int(len(data) * SAMPLE_RATE / rate)
        data = np.interp(np.linspace(0, len(data), n, endpoint=False), np.arange(len(data)), data).astype(np.float32)
    return data


# --- feedback sounds -----------------------------------------------------------
def _tone(path: Path, freqs: list[float], dur: float = 0.07, vol: float = 0.25) -> None:
    rate = 48000
    parts = []
    for f in freqs:
        t = np.arange(int(rate * dur)) / rate
        env = np.minimum(1, np.minimum(t, dur - t) / 0.01)
        parts.append(np.sin(2 * np.pi * f * t) * env * vol)
    audio = np.concatenate(parts)
    pcm = (audio * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


class Sounds:
    def __init__(self, enabled: bool):
        self.enabled = enabled
        d = CACHE_DIR / "sounds"
        d.mkdir(parents=True, exist_ok=True)
        self.files = {"start": d / "start.wav", "stop": d / "stop.wav", "cancel": d / "cancel.wav", "error": d / "error.wav"}
        specs = {"start": [660, 990], "stop": [990, 660], "cancel": [440, 330], "error": [300, 300, 300]}
        for name, path in self.files.items():
            if not path.exists():
                _tone(path, specs[name])

    def play(self, name: str) -> None:
        if not self.enabled:
            return
        try:
            subprocess.Popen(["pw-play", "--volume", "0.6", str(self.files[name])],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            log.debug("pw-play unavailable")
