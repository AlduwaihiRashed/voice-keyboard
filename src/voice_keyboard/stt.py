"""Speech-to-text with faster-whisper, GPU first, CPU fallback."""

from __future__ import annotations

import glob
import logging
import os
import sys
import time
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000


def nvidia_lib_dirs() -> list[str]:
    """Library folders of the pip-installed NVIDIA runtime (cuBLAS, cuDNN)."""
    dirs: list[str] = []
    for base in sys.path:
        dirs.extend(sorted(glob.glob(os.path.join(base, "nvidia", "*", "lib"))))
    return [d for d in dict.fromkeys(dirs) if os.path.isdir(d)]


def ensure_cuda_libs() -> None:
    """Re-exec the current process with LD_LIBRARY_PATH pointing at the NVIDIA wheels.

    The dynamic loader only reads LD_LIBRARY_PATH at process start, so setting it
    later has no effect on CTranslate2's dlopen() of cuBLAS/cuDNN.
    """
    if os.environ.get("VK_CUDA_LIBS_SET") == "1":
        return
    dirs = nvidia_lib_dirs()
    env = dict(os.environ, VK_CUDA_LIBS_SET="1")
    if dirs:
        env["LD_LIBRARY_PATH"] = ":".join(dirs + [p for p in env.get("LD_LIBRARY_PATH", "").split(":") if p])
    os.execve(sys.executable, [sys.executable, *sys.orig_argv[1:]], env)


def preload_cuda_libs() -> None:
    """In-process alternative to ensure_cuda_libs() (used by tests): load the NVIDIA
    libraries with RTLD_GLOBAL so later dlopen() calls by soname find them."""
    import ctypes

    order = ("cublasLt", "cublas", "cudnn")
    libs = []
    for d in nvidia_lib_dirs():
        libs.extend(glob.glob(os.path.join(d, "lib*.so*")))
    libs.sort(key=lambda p: next((i for i, k in enumerate(order) if os.path.basename(p).startswith("lib" + k)), 99))
    for lib in libs:
        try:
            ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            pass


def _whisper(name: str, **kw):
    """Load from the local cache first so startup works offline and makes no network calls."""
    from faster_whisper import WhisperModel

    try:
        return WhisperModel(name, local_files_only=True, **kw)
    except Exception:  # noqa: BLE001 - not cached yet: download
        return WhisperModel(name, **kw)


@dataclass
class Transcript:
    text: str
    speech_s: float
    audio_s: float
    seconds: float
    device: str
    dropped: str | None = None  # reason the text was discarded


class SpeechToText:
    def __init__(self, cfg: dict, on_fallback=None):
        self.cfg = cfg
        self.on_fallback = on_fallback
        self.model = None
        self.model_name = None
        self.device = None

    def load(self) -> None:
        c = self.cfg
        device = c["device"]
        if device == "auto":
            import ctranslate2

            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        if device == "cuda":
            if os.environ.get("VK_CUDA_LIBS_SET") != "1":
                preload_cuda_libs()
            try:
                t = time.monotonic()
                self.model = _whisper(c["model"], device="cuda", compute_type=c["compute_type"])
                self.device = "cuda"
                self.model_name = c["model"]
                self._warmup()
                log.info("loaded %s on cuda in %.1fs", c["model"], time.monotonic() - t)
                return
            except Exception as e:  # noqa: BLE001 - any CUDA/cuDNN failure falls back
                log.exception("GPU model failed to load")
                self._fallback(f"GPU speech model failed: {e}")
                return
        self._load_cpu()

    def _load_cpu(self) -> None:
        c = self.cfg
        model = c["model"] if c["device"] == "cpu" else c["cpu_model"]  # explicit "cpu" keeps `model`
        t = time.monotonic()
        self.model = _whisper(model, device="cpu", compute_type=c["cpu_compute_type"],
                                  cpu_threads=max(1, (os.cpu_count() or 4) - 2))
        self.device = "cpu"
        self.model_name = model
        self._warmup()
        log.info("loaded %s on cpu in %.1fs", model, time.monotonic() - t)

    def _fallback(self, reason: str) -> None:
        self.model = None
        self._load_cpu()
        if self.on_fallback:
            self.on_fallback(reason)

    def _warmup(self) -> None:
        rng = np.random.default_rng(0)
        noise = (rng.standard_normal(SAMPLE_RATE) * 0.001).astype(np.float32)
        segs, _ = self.model.transcribe(noise, language=self.cfg["language"], beam_size=1, vad_filter=False)
        list(segs)

    def speech_span(self, audio: np.ndarray) -> tuple[np.ndarray, float]:
        """Trim silence at both ends with Silero VAD; return (trimmed, speech seconds)."""
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        ts = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=300, speech_pad_ms=200))
        if not ts:
            return audio[:0], 0.0
        speech = sum(t["end"] - t["start"] for t in ts) / SAMPLE_RATE
        start = max(0, ts[0]["start"] - int(0.1 * SAMPLE_RATE))
        end = min(len(audio), ts[-1]["end"] + int(0.2 * SAMPLE_RATE))
        return audio[start:end], speech

    def transcribe(self, audio: np.ndarray) -> Transcript:
        c = self.cfg
        t0 = time.monotonic()
        audio_s = len(audio) / SAMPLE_RATE
        trimmed, speech_s = self.speech_span(audio)
        if speech_s * 1000 < c["min_speech_ms"]:
            return Transcript("", speech_s, audio_s, time.monotonic() - t0, self.device, "no speech")

        try:
            text, no_speech = self._run(trimmed)
        except Exception as e:  # noqa: BLE001
            if self.device != "cuda":
                raise
            log.exception("GPU transcription failed")
            self._fallback(f"GPU transcription failed: {e}")
            text, no_speech = self._run(trimmed)

        dropped = None
        if text.strip().lower() in {b.lower() for b in c["blocklist"]}:
            dropped = "blocklisted phrase"
        elif text.lower().startswith("vocabulary:"):
            dropped = "prompt echo"
        elif no_speech > c["no_speech_threshold"] and speech_s < 1.0:
            dropped = "probably not speech"
        return Transcript("" if dropped else text, speech_s, audio_s, time.monotonic() - t0, self.device, dropped)

    def _run(self, audio: np.ndarray) -> tuple[str, float]:
        c = self.cfg
        vocab = c.get("vocabulary") or []
        prompt = ("Vocabulary: " + ", ".join(vocab) + ".") if vocab else None
        segments, _ = self.model.transcribe(
            audio,
            language=c["language"],
            beam_size=c["beam_size"],
            vad_filter=True,
            condition_on_previous_text=False,
            initial_prompt=prompt,
            without_timestamps=True,
        )
        segs = list(segments)
        text = " ".join(s.text.strip() for s in segs).strip()
        no_speech = max((s.no_speech_prob for s in segs), default=1.0)
        return text, no_speech
