from voice_keyboard.cleanup.llm import Polisher, accept

ORIG = "Let's meet on Tuesday, no, Wednesday at 3 to review the Hyprland config."


def test_accepts_self_correction():
    out = "Let's meet on Wednesday at 3 to review the Hyprland config."
    assert accept(ORIG, out) == out


def test_accepts_punctuation_fix():
    assert accept("so what do you think", "So, what do you think?") == "So, what do you think?"


def test_strips_quotes_and_preamble():
    assert accept("hello there my friend", '"Hello there, my friend."') == "Hello there, my friend."
    assert accept("hello there my friend", "Here is the cleaned text: Hello there, my friend.") == "Hello there, my friend."


def test_strips_think_block():
    assert accept("hello there my friend", "<think>\nok\n</think>\nHello there, my friend.") == "Hello there, my friend."


def test_rejects_answering_a_question():
    q = "What is the capital of France?"
    assert accept(q, "The capital of France is Paris.") is None


def test_rejects_following_instruction():
    assert accept("Write a poem about cats.", "Soft paws upon the windowsill,\nwhiskers twitching, never still.") is None


def test_rejects_too_long():
    assert accept("Send the report.", "Send the report to the team by Friday afternoon please.") is None


def test_rejects_rewording():
    src = "I think we should probably move the meeting to next week."
    assert accept(src, "Let's reschedule the meeting for the following week.") is None


def test_rejects_summary():
    src = ("So the build failed because the cache was stale and then the tests timed out on the CI runner "
           "and I had to restart it twice before it went green.")
    assert accept(src, "The build failed due to a stale cache.") is None


def test_rejects_empty():
    assert accept("hello there", "") is None
    assert accept("hello there", '""') is None


def test_rejects_new_content_words():
    assert accept("Call Sarah tomorrow morning about the invoice.",
                  "Call Sarah tomorrow morning about the overdue invoice payment.") is None


def test_keeps_technical_terms():
    src = "run uv sync then restart the voice keyboard service"
    out = "Run uv sync, then restart the voice keyboard service."
    assert accept(src, out) == out


def test_polish_skips_short_and_falls_back_when_down():
    p = Polisher({"url": "http://127.0.0.1:9", "model": "x", "timeout_ms": 200, "min_words": 4,
                  "keep_alive": "1m", "max_length_ratio": 1.3, "min_similarity": 0.6})
    assert p.polish("yes please") == ("yes please", "skipped: short")
    text, status = p.polish("this should come back unchanged")
    assert text == "this should come back unchanged" and status.startswith("failed")
