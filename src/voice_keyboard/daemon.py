"""The voice-keyboard daemon: socket server and the record → transcribe → clean → type pipeline."""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import queue
import signal
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import config as config_mod
from .config import SOCKET_PATH, STATE_DIR

log = logging.getLogger("voice_keyboard")


@dataclass
class Take:
    audio: object
    window: dict
    released_at: float
    toggle: bool


@dataclass
class Stats:
    last_raw: str = ""
    last_rules: str = ""
    last_text: str = ""
    last_timings: dict = field(default_factory=dict)
    count: int = 0


class Daemon:
    def __init__(self, cfg: dict):
        from .audio import Recorder, Sounds
        from .cleanup.llm import Polisher
        from .feedback import Feedback
        from .inject import Injector
        from .stt import SpeechToText

        self.cfg = cfg
        self.feedback = Feedback(cfg["feedback"]["notifications"])
        self.sounds = Sounds(cfg["audio"]["sounds"])
        self.recorder = Recorder(cfg["audio"], on_limit=self._on_limit, on_error=self._on_mic_error)
        self.stt = SpeechToText(cfg["stt"], on_fallback=self._on_stt_fallback)
        self.polisher = Polisher(cfg["cleanup"]["llm"])
        self.injector = Injector(cfg["inject"])
        self.stats = Stats()

        self.lock = threading.RLock()
        self.started_at: float | None = None
        self.toggle_mode = False
        self.feedback_shown = False
        self._feedback_timer: threading.Timer | None = None
        self.stt_ready = threading.Event()
        self.llm_ready = False
        self.queue: queue.Queue[Take] = queue.Queue()
        self.busy = False
        self._shutdown = threading.Event()

    # --- startup ------------------------------------------------------------
    def start_background(self) -> None:
        try:
            self.recorder.open()
        except Exception as e:  # noqa: BLE001
            log.error("microphone failed to open: %s", e)
            self.feedback.error("Voice keyboard: no microphone", f"{e}\nCheck the input device in pavucontrol, then: vk reload")
        threading.Thread(target=self._load_models, name="load", daemon=True).start()
        threading.Thread(target=self._worker, name="worker", daemon=True).start()

    def _load_models(self) -> None:
        try:
            self.stt.load()
        except Exception as e:  # noqa: BLE001
            log.exception("speech model failed to load")
            self.feedback.error("Voice keyboard: speech model failed", str(e))
            return
        self.stt_ready.set()
        self._prepare_llm()

    def _prepare_llm(self) -> None:
        llm = self.cfg["cleanup"]["llm"]
        self.llm_ready = False
        if not llm["enabled"]:
            return
        if not self.polisher.available():
            log.warning("ollama or model %s unavailable; AI polish disabled until reload", llm["model"])
            self.feedback.error("Voice keyboard: AI polish unavailable",
                                f"Ollama isn't running or model {llm['model']} isn't pulled.\n"
                                f"Fix: systemctl --user start ollama && ollama pull {llm['model']}, then vk reload.\n"
                                "Rule-based cleanup still works.")
            return
        self.llm_ready = self.polisher.warmup()
        log.info("ai polish %s (%s)", "ready" if self.llm_ready else "failed warmup", llm["model"])

    # --- callbacks ------------------------------------------------------------
    def _on_limit(self) -> None:
        log.info("max recording length reached")
        self.cmd_stop(force=True)

    def _on_mic_error(self, msg: str) -> None:
        self.feedback.error("Voice keyboard: microphone problem", msg)

    def _on_stt_fallback(self, reason: str) -> None:
        self.feedback.error("Voice keyboard: using CPU", f"{reason}\nTranscription will be slower. Restart with: systemctl --user restart voice-keyboard")

    # --- commands -------------------------------------------------------------
    def cmd_start(self, toggle: bool = False) -> dict:
        with self.lock:
            if self.started_at is not None:
                return {"ok": True, "state": "recording"}
            self.recorder.start()
            self.started_at = time.monotonic()
            self.toggle_mode = toggle
            self.feedback_shown = False
            delay = 0 if toggle else self.cfg["hotkey"]["min_hold_ms"] / 1000
            self._feedback_timer = threading.Timer(delay, self._show_recording)
            self._feedback_timer.daemon = True
            self._feedback_timer.start()
        return {"ok": True, "state": "recording"}

    def _show_recording(self) -> None:
        with self.lock:
            if self.started_at is None or self.feedback_shown:
                return
            self.feedback_shown = True
            toggle = self.toggle_mode
        self.sounds.play("start")
        self.feedback.recording(toggle)

    def _reset(self) -> tuple[float | None, bool, bool]:
        if self._feedback_timer:
            self._feedback_timer.cancel()
        started, shown, toggle = self.started_at, self.feedback_shown, self.toggle_mode
        self.started_at, self.feedback_shown, self.toggle_mode = None, False, False
        return started, shown, toggle

    def cmd_stop(self, force: bool = False) -> dict:
        with self.lock:
            if self.started_at is None:
                return {"ok": True, "state": "idle"}
            held_ms = (time.monotonic() - self.started_at) * 1000
            if not force and not self.toggle_mode and held_ms < self.cfg["hotkey"]["min_hold_ms"]:
                self.recorder.cancel()
                self._reset()
                return {"ok": True, "state": "idle", "ignored": f"held {held_ms:.0f} ms"}
            audio = self.recorder.stop()
            _, shown, toggle = self._reset()
        from .inject import hypr

        window = hypr.active_window()
        if not shown:
            self.sounds.play("start")
        self.sounds.play("stop")
        self.feedback.transcribing()
        self.queue.put(Take(audio, window, time.monotonic(), toggle))
        return {"ok": True, "state": "processing", "seconds": round(len(audio) / 16000, 2)}

    def cmd_cancel(self) -> dict:
        with self.lock:
            if self.started_at is None:
                return {"ok": True, "state": "idle"}
            self.recorder.cancel()
            _, shown, _ = self._reset()
        if shown:
            self.sounds.play("cancel")
            self.feedback.clear()
        return {"ok": True, "state": "idle", "cancelled": True}

    def cmd_toggle(self) -> dict:
        with self.lock:
            recording = self.started_at is not None
        return self.cmd_stop(force=True) if recording else self.cmd_start(toggle=True)

    def cmd_status(self) -> dict:
        with self.lock:
            state = "recording" if self.started_at is not None else ("processing" if self.busy or not self.queue.empty() else "idle")
        return {
            "ok": True,
            "state": state,
            "stt": {"ready": self.stt_ready.is_set(), "device": self.stt.device,
                    "model": self.cfg["stt"]["model"] if self.stt.device == "cuda" else self.cfg["stt"]["cpu_model"]},
            "llm": {"enabled": self.cfg["cleanup"]["llm"]["enabled"], "ready": self.llm_ready,
                    "model": self.cfg["cleanup"]["llm"]["model"]},
            "mic": str(getattr(self.recorder._stream, "device", None)),
            "dictations": self.stats.count,
            "last_timings": self.stats.last_timings,
        }

    def cmd_last(self) -> dict:
        if not self.stats.last_text:
            return {"ok": False, "error": "nothing dictated yet"}
        r = self.injector.inject(self.stats.last_text)
        return {"ok": r.ok, "text": self.stats.last_text, "method": r.method}

    def cmd_reload(self) -> dict:
        new = config_mod.load()
        old = self.cfg
        mic_changed = new["audio"]["device"] != old["audio"]["device"]
        note = None
        if new["stt"] != old["stt"]:
            note = "speech model settings apply after: systemctl --user restart voice-keyboard"
            new["stt"] = old["stt"]
        self.cfg = new
        self.recorder.cfg = new["audio"]
        self.sounds.enabled = new["audio"]["sounds"]
        self.feedback.enabled = new["feedback"]["notifications"]
        self.polisher.cfg = new["cleanup"]["llm"]
        self.injector.cfg = new["inject"]
        if mic_changed:
            try:
                self.recorder.reopen()
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "error": f"could not open microphone: {e}"}
        threading.Thread(target=self._prepare_llm, daemon=True).start()
        return {"ok": True, "note": note} if note else {"ok": True}

    def cmd_file(self, path: str, polish: bool = True) -> dict:
        """Run the pipeline on a WAV file without typing anything (for tests/benchmarks)."""
        from .audio import load_wav

        self.stt_ready.wait(timeout=300)
        audio = load_wav(Path(path))
        result = self._process(audio, window={"class": ""}, inject=False, polish=polish)
        return {"ok": True, **result}

    # --- pipeline ---------------------------------------------------------------
    def _worker(self) -> None:
        while not self._shutdown.is_set():
            take = self.queue.get()
            self.busy = True
            try:
                if not self.stt_ready.wait(timeout=300):
                    self.feedback.error("Voice keyboard: speech model not loaded", "See: journalctl --user -u voice-keyboard")
                    continue
                result = self._process(take.audio, take.window, inject=True, released_at=take.released_at)
                if not result.get("text"):
                    self.feedback.clear()
                    if result.get("dropped") and result["dropped"] != "no speech":
                        log.info("dropped transcript: %s", result["dropped"])
            except Exception as e:  # noqa: BLE001
                log.exception("pipeline failed")
                self.sounds.play("error")
                self.feedback.error("Voice keyboard: dictation failed", str(e))
            finally:
                self.busy = False

    def _process(self, audio, window: dict, inject: bool, polish: bool = True, released_at: float | None = None) -> dict:
        from .cleanup import rules

        t0 = released_at or time.monotonic()
        timings: dict[str, float] = {}
        tr = self.stt.transcribe(audio)
        timings["stt_ms"] = round(tr.seconds * 1000)
        out: dict = {"raw": tr.text, "dropped": tr.dropped, "audio_s": round(tr.audio_s, 2),
                     "speech_s": round(tr.speech_s, 2), "device": tr.device}
        if not tr.text:
            out["text"] = ""
            return out

        text = tr.text
        if self.cfg["cleanup"]["rules"]:
            t = time.monotonic()
            text = rules.clean(text, self.cfg["cleanup"]["keep_repeats"])
            timings["rules_ms"] = round((time.monotonic() - t) * 1000, 2)
        out["rules"] = text

        llm = self.cfg["cleanup"]["llm"]
        cls = window.get("class", "")
        if polish and llm["enabled"] and self.llm_ready and text and cls not in llm["skip_classes"]:
            t = time.monotonic()
            text, status = self.polisher.polish(text)
            timings["llm_ms"] = round((time.monotonic() - t) * 1000)
            out["llm"] = status
        out["text"] = text

        if inject and text:
            self.feedback.clear()
            t = time.monotonic()
            r = self.injector.inject(text, window)
            timings["inject_ms"] = round((time.monotonic() - t) * 1000)
            out["method"] = r.method
            if not r.ok:
                self.feedback.error("Voice keyboard: could not type the text",
                                    f"Window class {cls!r}. The text is on the clipboard; try: vk last, "
                                    f"or set [inject.apps] \"{cls}\" = \"wtype\"")
                from .inject import paste
                paste.copy_text(text)
        timings["total_ms"] = round((time.monotonic() - t0) * 1000)
        out["timings"] = timings
        log.info("dictation: %.1fs audio, %s on %s, %s", tr.audio_s, timings, cls or "-", out.get("llm", "no polish"))
        log.debug("raw=%r rules=%r final=%r", tr.text, out["rules"], text)

        self.stats.count += 1
        self.stats.last_raw, self.stats.last_rules, self.stats.last_text = tr.text, out["rules"], text
        self.stats.last_timings = timings
        if inject:
            self._history(out, cls)
        return out

    def _history(self, out: dict, cls: str) -> None:
        fb = self.cfg["feedback"]
        if not fb["history"]:
            return
        path = STATE_DIR / "history.jsonl"
        try:
            lines = path.read_text().splitlines() if path.exists() else []
            entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "window": cls, **{k: out.get(k) for k in
                     ("raw", "rules", "text", "llm", "method", "audio_s", "timings")}}
            lines = (lines + [json.dumps(entry)])[-fb["history_size"]:]
            path.write_text("\n".join(lines) + "\n")
            path.chmod(0o600)
        except OSError:
            log.exception("history write failed")

    # --- socket server -----------------------------------------------------------
    def handle(self, req: dict) -> dict:
        cmd = req.get("cmd")
        handlers = {
            "start": lambda: self.cmd_start(),
            "stop": lambda: self.cmd_stop(),
            "cancel": self.cmd_cancel,
            "toggle": self.cmd_toggle,
            "status": self.cmd_status,
            "last": self.cmd_last,
            "reload": self.cmd_reload,
            "file": lambda: self.cmd_file(req["path"], req.get("polish", True)),
            "ping": lambda: {"ok": True},
        }
        if cmd not in handlers:
            return {"ok": False, "error": f"unknown command {cmd!r}"}
        return handlers[cmd]()

    def serve(self) -> None:
        if SOCKET_PATH.exists():
            SOCKET_PATH.unlink()
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(SOCKET_PATH))
        os.chmod(SOCKET_PATH, 0o600)
        srv.listen(16)
        log.info("listening on %s", SOCKET_PATH)

        def client(conn: socket.socket) -> None:
            with conn:
                try:
                    data = b""
                    while not data.endswith(b"\n"):
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                    resp = self.handle(json.loads(data or b"{}"))
                except Exception as e:  # noqa: BLE001
                    log.exception("command failed")
                    resp = {"ok": False, "error": str(e)}
                try:
                    conn.sendall((json.dumps(resp) + "\n").encode())
                except OSError:
                    pass

        while not self._shutdown.is_set():
            try:
                conn, _ = srv.accept()
            except OSError:
                break
            threading.Thread(target=client, args=(conn,), daemon=True).start()
        srv.close()

    def shutdown(self, *_):
        self._shutdown.set()
        self.recorder.close()
        try:
            SOCKET_PATH.unlink()
        except OSError:
            pass
        os._exit(0)


def setup_logging() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    level = logging.DEBUG if os.environ.get("VK_DEBUG") else logging.INFO
    root = logging.getLogger()
    root.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    err = logging.StreamHandler()
    err.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root.addHandler(err)
    fh = logging.handlers.RotatingFileHandler(STATE_DIR / "log", maxBytes=1_000_000, backupCount=2)
    fh.setFormatter(fmt)
    root.addHandler(fh)


def main() -> None:
    from .stt import ensure_cuda_libs

    ensure_cuda_libs()
    setup_logging()
    cfg = config_mod.load()
    d = Daemon(cfg)
    signal.signal(signal.SIGTERM, d.shutdown)
    signal.signal(signal.SIGINT, d.shutdown)
    d.start_background()
    d.serve()


if __name__ == "__main__":
    main()
