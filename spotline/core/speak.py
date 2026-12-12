"""Text normalisation for text-to-speech.

Twilio's own guidance is blunt: write numbers as words, spell out dates, drop
symbols. A phone agent that says "one thousand five hundred won slash hour" or
reads a gate code as "four thousand eight hundred twenty-one" loses the caller in
the first ten seconds, so this module is part of the product, not a detail.

It also protects the fact guard: what is spoken is what was checked.
"""

from __future__ import annotations

import re

EN_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
           "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
           "sixteen", "seventeen", "eighteen", "nineteen"]
EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
           "eighty", "ninety"]
KO_HOUR = {1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯", 6: "여섯", 7: "일곱",
           8: "여덟", 9: "아홉", 10: "열", 11: "열한", 12: "열두"}
KO_DIGIT = {"0": "공", "1": "일", "2": "이", "3": "삼", "4": "사", "5": "오",
            "6": "육", "7": "칠", "8": "팔", "9": "구"}


def en_number(n: int) -> str:
    if n < 0:
        return "minus " + en_number(-n)
    if n < 20:
        return EN_ONES[n]
    if n < 100:
        tens, rest = divmod(n, 10)
        return EN_TENS[tens] + ("" if rest == 0 else " " + EN_ONES[rest])
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        head = EN_ONES[hundreds] + " hundred"
        return head if rest == 0 else head + " " + en_number(rest)
    for size, label in ((1_000_000_000, "billion"), (1_000_000, "million"), (1000, "thousand")):
        if n >= size:
            head = en_number(n // size) + " " + label
            rest = n % size
            return head if rest == 0 else head + " " + en_number(rest)
    return str(n)


def ko_number(n: int) -> str:
    if n == 0:
        return "영"
    parts = []
    units = [(10000, "만"), (1000, "천"), (100, "백"), (10, "십")]
    rest = n
    for value, label in units:
        if rest >= value:
            head, rest = divmod(rest, value)
            if head == 1 and value >= 10:
                parts.append(label)
            else:
                parts.append(ko_number(head) + label)
    if rest:
        parts.append(KO_DIGIT[str(rest)])
    return "".join(parts)


def read_code(code: str, lang: str = "en-US") -> str:
    """A gate code is read digit by digit, with a beat between digits."""
    digits = [c for c in str(code) if c.isdigit()]
    if lang.startswith("ko"):
        return ", ".join(KO_DIGIT[d] for d in digits)
    return ", ".join("zero" if d == "0" else EN_ONES[int(d)] for d in digits)


def number(n: int, lang: str = "en-US") -> str:
    return ko_number(int(n)) if lang.startswith("ko") else en_number(int(n))


def won(amount: int, lang: str = "en-US") -> str:
    if lang.startswith("ko"):
        return f"{ko_number(int(amount))} 원"
    return f"{en_number(int(amount))} won"


def minutes(n: int, lang: str = "en-US") -> str:
    if lang.startswith("ko"):
        return f"{ko_number(int(n))}분"
    return f"{en_number(int(n))} minute" + ("" if n == 1 else "s")


def clock(epoch: float, lang: str = "en-US") -> str:
    """A wall-clock time, already in words, in Korea Standard Time."""
    import time as _time

    stamp = _time.gmtime(epoch + 9 * 3600)
    hour, minute = stamp.tm_hour, stamp.tm_min
    h12 = hour % 12 or 12
    if lang.startswith("ko"):
        # Korean hours use native numerals: 열두 시, not 십이 시.
        if minute:
            return f"{KO_HOUR[h12]}시 {ko_number(minute)}분"
        return f"{KO_HOUR[h12]}시"
    part = "in the morning" if hour < 12 else ("in the afternoon" if hour < 18 else "in the evening")
    if minute == 0:
        return f"{en_number(h12)} o'clock {part}"
    return f"{en_number(h12)} {en_number(minute)} {part}"


def for_tts(text: str, lang: str = "en-US") -> str:
    """Make model output speakable. Never changes a meaning, only its shape."""
    if not text:
        return ""
    out = text.strip()
    out = out.replace("**", "").replace("*", "")
    out = re.sub(r"[#`>_|]+", " ", out)
    out = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", "", out)
    out = re.sub(r"\([^)]*\)", "", out)          # asides are noise on the phone
    out = re.sub(r"\s+", " ", out)

    # Currency: ₩1,500 / 1500원 / 1500 KRW
    def _money(m: re.Match[str]) -> str:
        return won(int(m.group(1).replace(",", "")), lang)

    out = re.sub(r"[₩]\s?([\d,]+)", _money, out)
    out = re.sub(r"([\d,]+)\s*(?:원|krw)\b", _money, out, flags=re.IGNORECASE)

    # Percent
    out = re.sub(r"(\d+)\s?%", lambda m: f"{m.group(1)} percent", out)

    # Remaining integers, thousands-separated or not.
    def _int(m: re.Match[str]) -> str:
        value = int(m.group(0).replace(",", ""))
        return ko_number(value) if lang.startswith("ko") else en_number(value)

    out = re.sub(r"\b\d{1,3}(?:,\d{3})+\b", _int, out)
    out = re.sub(r"\b\d+\b", _int, out)

    # Collapse punctuation runs the way a speaker would.
    out = re.sub(r"\s*·\s*", ", ", out)
    out = re.sub(r"\s+([,.;!?])", r"\1", out)
    out = re.sub(r"([,.;!?])\1+", r"\1", out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out


def split_for_streaming(text: str, max_chars: int = 90) -> list[str]:
    """Split a reply into the chunks we hand to Conversation Relay.

    The first chunk is deliberately short: Twilio starts speaking as soon as it
    has one, so the caller hears a voice ~200 ms earlier.
    """
    text = text.strip()
    if not text:
        return []
    sentences = re.split(r"(?<=[.!?。])\s+", text)
    chunks: list[str] = []
    buf = ""
    for sentence in sentences:
        if not sentence:
            continue
        if len(buf) + len(sentence) + 1 <= max_chars:
            buf = (buf + " " + sentence).strip()
        else:
            if buf:
                chunks.append(buf)
            buf = sentence
    if buf:
        chunks.append(buf)
    if len(chunks) == 1 and len(chunks[0]) > max_chars:
        head = chunks[0]
        cut = head.rfind(",", 0, max_chars)
        cut = cut if cut > 30 else head.rfind(" ", 0, max_chars)
        if cut > 0:
            return [head[: cut + 1].strip(), head[cut + 1 :].strip()]
    return chunks
