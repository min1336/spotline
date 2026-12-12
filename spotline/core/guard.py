"""The fact guard: the LLM may choose the words, never the numbers.

A phone agent that invents "two spaces left" or "about ten minutes' walk" is worse
than one that stutters. Every reply produced by a language model is scanned here
before it reaches TTS; any number or lot name that is not in the fact packet
replaces the whole reply with a deterministic template that *is* in the packet.

This is deliberately crude — a set comparison, not a second model. It has to be
explainable to a judge in one sentence and impossible to argue with.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

EN_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
    "ninety": 90,
}
# "hundred" multiplies like a scale word ("fifteen hundred" = 1500), it does not add.
EN_SCALE = {"hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
KO_DIGITS = {"영": 0, "공": 0, "일": 1, "이": 2, "삼": 3, "사": 4, "오": 5,
             "육": 6, "칠": 7, "팔": 8, "구": 9}
KO_SCALE = {"십": 10, "백": 100, "천": 1000}


@dataclass
class GuardResult:
    ok: bool
    bad_ints: list[int] = field(default_factory=list)
    bad_names: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str:
        bits = []
        if self.bad_ints:
            bits.append("numbers " + ", ".join(str(i) for i in self.bad_ints))
        if self.bad_names:
            bits.append("names " + ", ".join(self.bad_names))
        return "; ".join(bits)


def _en_run_to_int(words: list[str]) -> int | None:
    total = 0
    current = 0
    seen = False
    for word in words:
        if word in EN_UNITS:
            current += EN_UNITS[word]
            seen = True
        elif word in EN_SCALE:
            current = max(1, current) * EN_SCALE[word]
            total += current
            current = 0
            seen = True
        else:
            return None
    if not seen:
        return None
    return total + current


def _ko_token_to_int(token: str) -> int | None:
    if not token or any(ch not in KO_DIGITS and ch not in KO_SCALE for ch in token):
        return None
    total = 0
    current = 0
    for ch in token:
        if ch in KO_DIGITS:
            current = KO_DIGITS[ch]
        else:
            total += max(1, current) * KO_SCALE[ch]
            current = 0
    return total + current


def ints_in(text: str) -> set[int]:
    """Every number a listener would hear, from digits or from words.

    Number words only combine while nothing but whitespace separates them, so
    "one thousand five hundred" is 1500 and "six, three, zero, five" is four
    digits — which is exactly how a gate code is read aloud.
    """
    found: set[int] = set()
    if not text:
        return found

    for match in re.finditer(r"\d+(?:[.,]\d+)?", text):
        raw = match.group(0)
        if "," in raw and re.fullmatch(r"\d{1,3}(?:,\d{3})+", raw):
            found.add(int(raw.replace(",", "")))
        elif "." in raw:
            whole, frac = raw.split(".")
            found.add(int(whole))
            found.add(int(frac))
        else:
            found.add(int(raw))

    run: list[str] = []

    def flush() -> None:
        nonlocal run
        if run:
            value = _en_run_to_int([w for w in run if w != "and"])
            if value is not None:
                found.add(value)
        run = []

    for token in re.finditer(r"[A-Za-z]+|[가-힣]+|[,.;:!?—–\-()]", text):
        piece = token.group(0)
        low = piece.lower()
        if piece in ",.;:!?—–-()":
            flush()
            continue
        if low in EN_UNITS or low in EN_SCALE or low == "and":
            run.append(low)
            continue
        if all(ch in KO_DIGITS or ch in KO_SCALE for ch in piece):
            flush()
            value = _ko_token_to_int(piece)
            if value is not None:
                found.add(value)
            continue
        flush()
    flush()
    return found


def allowed_ints(facts: dict, extra: tuple[int, ...] = ()) -> set[int]:
    """Numbers the reply is allowed to contain: everything in the fact packet."""
    packed = json.dumps(facts, ensure_ascii=False, default=str)
    return ints_in(packed) | set(extra)


_LOT_NAME = re.compile(r"\b([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,2})\s"
                       r"(Lot|Station|Tower|Market|Annex|Rooftop|West|East)\b")


def check(reply: str, facts: dict, extra_ints: tuple[int, ...] = (),
          allowed_names: tuple[str, ...] = ()) -> GuardResult:
    permitted = allowed_ints(facts, extra_ints)
    bad = sorted(n for n in ints_in(reply) if n not in permitted)

    bad_names: list[str] = []
    if allowed_names:
        known = {name.lower() for name in allowed_names}
        for match in _LOT_NAME.finditer(reply):
            phrase = match.group(0).strip().lower()
            if not any(phrase.startswith(k) or k.startswith(phrase) for k in known):
                bad_names.append(match.group(0).strip())

    return GuardResult(ok=not bad and not bad_names, bad_ints=bad, bad_names=bad_names)
