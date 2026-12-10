"""Layer A cleanup: deterministic filler, stutter and repeat removal.

Pure string processing, no dependencies, well under a millisecond per call.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# Pure fillers: always removed wherever they appear as a standalone word.
_FILLERS = r"(?:u+m+|u+h+|e+r+m*|a+h+|h+m+|m+h*m+|mhm)"
# Acknowledgements: removed only when they are not the whole sentence.
_ACKS = r"(?:uh-huh|mm-hmm)"
# Discourse markers: removed only where punctuation shows they are fillers.
_DISCOURSE = r"(?:you know|i mean|like|you see|kind of|sort of)"
# Markers that are safe to drop at a sentence start when followed by a comma.
_DISCOURSE_START = r"(?:you know|i mean|like|so like)"

# Word doubles that are grammatical and must never be collapsed.
_ALWAYS_KEEP = {"that", "had", "is"}

_WORD = r"[\w']+"
_SENT_START = r"(^|(?<=[.!?])\s+)"

_RE_FILLER_BETWEEN_COMMAS = re.compile(rf"(?i),\s*(?<!-)\b{_FILLERS}\b(?!-)\s*,")
_RE_FILLER = re.compile(rf"(?i)(?<!-)\b{_FILLERS}\b(?!-)[,]?")
_RE_ACK = re.compile(rf"(?i)\b{_ACKS}\b[,]?")
_RE_DISCOURSE_COMMAS = re.compile(rf"(?i),\s*\b{_DISCOURSE}\b\s*,")
_RE_DISCOURSE_START = re.compile(rf"(?i){_SENT_START}\b{_DISCOURSE_START}\b\s*,\s*")
_RE_DISCOURSE_END = re.compile(rf"(?i),\s*\b(?:you know|i mean|like)\b\s*(?=[.!?]|$)")
_RE_STUTTER_SPACED = re.compile(r"(?i)\b(\w{1,6})-\s+(?=\1)")
_RE_STUTTER_INWORD = re.compile(r"(?i)\b([a-z])-(?=\1[a-z])")


def _is_whole_sentence(text: str, start: int, end: int) -> bool:
    before = text[:start].rstrip()
    after = text[end:].lstrip(" ,")
    return (not before or before[-1] in ".!?") and (not after or after[0] in ".!?")


def _remove_acks(text: str) -> str:
    out, pos = [], 0
    for m in _RE_ACK.finditer(text):
        if _is_whole_sentence(text, m.start(), m.end()):
            continue
        out.append(text[pos : m.start()])
        pos = m.end()
    out.append(text[pos:])
    return "".join(out)


def _collapse_repeats(text: str, keep: set[str]) -> str:
    """Collapse immediate repeats of 1-4 word phrases ("we should we should")."""
    for n in range(4, 0, -1):
        phrase = rf"{_WORD}(?:[\s,]+{_WORD}){{{n - 1}}}"
        pattern = re.compile(rf"(?i)\b({phrase})(?:[\s,]+\1\b)+")

        def repl(m: re.Match[str]) -> str:
            first = m.group(1)
            words = re.findall(_WORD, first)
            if n == 1:
                w = words[0].lower()
                if w in keep or w in _ALWAYS_KEEP or w.isdigit():
                    return m.group(0)
            return first

        text = pattern.sub(repl, text)
    return text


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)  # no space before punctuation
    text = re.sub(r",(\s*,)+", ",", text)  # doubled commas
    text = re.sub(r",\s*([.!?;:])", r"\1", text)  # comma before sentence end
    text = re.sub(r"([.!?])\s*,", r"\1", text)  # comma right after sentence end
    text = re.sub(r"^[\s,;:]+", "", text)  # leading junk
    text = re.sub(r"[\s,;:]+$", "", text)  # trailing junk
    text = re.sub(r"([,;:])(?=[^\s\d])", r"\1 ", text)  # space after comma
    text = re.sub(r"\.{3}(?:\s*\.{3})+", "...", text)
    text = re.sub(r"\.{4,}", "...", text)
    text = text.strip()
    if not re.search(r"\w", text):
        return ""
    return _capitalise(text)


_ABBREV = re.compile(r"(?i)\b(?:e\.g|i\.e|etc|vs|mr|mrs|ms|dr)\.$")


def _capitalise(text: str) -> str:
    if not text:
        return text
    chars = list(text)
    i = next((k for k, c in enumerate(chars) if c.isalpha()), None)
    if i is not None and i < 3:
        chars[i] = chars[i].upper()
    for m in re.finditer(r"[.!?]\s+([a-z])", text):
        if _ABBREV.search(text[: m.start() + 1]) or text[max(0, m.start() - 2) : m.start() + 1] == "...":
            continue
        chars[m.start(1)] = chars[m.start(1)].upper()
    return "".join(chars)


def clean(text: str, keep_repeats: Iterable[str] = ("very", "no", "bye", "so")) -> str:
    """Return ``text`` with fillers, stutters and accidental repeats removed."""
    keep = {w.lower() for w in keep_repeats}
    t = " " + text.strip() + " "

    # Fillers. "a, um, b" loses both commas; otherwise the filler and its comma go.
    t = _remove_acks(t)
    t = _RE_FILLER_BETWEEN_COMMAS.sub(" ", t)
    t = _RE_FILLER.sub(" ", t)
    t = _tidy(t)

    # Discourse markers, only where punctuation marks them as fillers.
    t = _RE_DISCOURSE_COMMAS.sub(" ", t)
    t = _RE_DISCOURSE_START.sub(lambda m: m.group(1) or "", t)
    t = _RE_DISCOURSE_END.sub("", t)

    # Stutters: "th- the" -> "the", "w-what" -> "what".
    t = _RE_STUTTER_SPACED.sub("", t)
    t = _RE_STUTTER_INWORD.sub("", t)

    t = _collapse_repeats(t, keep)
    return _tidy(t)
