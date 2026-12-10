"""End-to-end speech tests. Slow (loads the speech model): run with VK_E2E=1 uv run pytest tests/test_e2e.py"""

import os
import time
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(os.environ.get("VK_E2E") != "1", reason="set VK_E2E=1 (needs the speech model)")

AUDIO = Path(__file__).parent / "audio"


@pytest.fixture(scope="module")
def stt():
    from voice_keyboard.config import DEFAULTS
    from voice_keyboard.stt import SpeechToText

    s = SpeechToText(dict(DEFAULTS["stt"], device=os.environ.get("VK_DEVICE", "cuda")))
    s.load()
    return s


def test_jfk_sample(stt):
    from voice_keyboard.audio import load_wav
    from voice_keyboard.cleanup.rules import clean

    audio = load_wav(AUDIO / "sample_jfk.wav")
    t = time.monotonic()
    tr = stt.transcribe(audio)
    elapsed = time.monotonic() - t
    text = clean(tr.text).lower()
    assert "ask not what your country can do for you" in text
    print(f"\n{tr.audio_s:.1f}s audio -> {elapsed * 1000:.0f} ms on {tr.device}: {tr.text}")


def test_silence_is_dropped(stt):
    rng = np.random.default_rng(1)
    noise = (rng.standard_normal(16000 * 3) * 0.002).astype(np.float32)
    assert stt.transcribe(noise).text == ""
