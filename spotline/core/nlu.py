"""Deterministic language understanding.

Two jobs:

1. **Rescue the call when the LLM is slow, down, or returns nonsense.** A caller
   saying "two hours" must never depend on a network round trip.
2. **Pin the unambiguous parts of an utterance** (digits, yes/no, ordinals, a
   quoted height) so an LLM cannot drift on them. Numbers that reach a caller's
   ear come from here or from the data, never from generation.

Handles English and Korean, because the number this agent runs on is Korean.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

HANGUL = re.compile(r"[\uac00-\ud7a3]")

EN_UNITS = {
    "zero": 0, "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "ninety": 90, "hundred": 100, "half": 0.5,
}
KO_UNITS = {
    "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7,
    "여덟": 8, "아홉": 9, "열": 10, "반": 0.5,
}

ORDINALS = {
    1: ("first", "1st", "one", "첫", "첫번째", "첫 번째", "앞", "전자"),
    2: ("second", "2nd", "two", "둘째", "두번째", "두 번째", "뒤", "후자"),
    3: ("third", "3rd", "세번째", "세 번째"),
}

YES = ("yes", "yeah", "yep", "yup", "sure", "ok", "okay", "correct", "right",
       "please", "go ahead", "do it", "sounds good", "perfect", "that one",
       "네", "예", "응", "어", "좋아", "맞아", "그래", "해줘")
NO = ("no", "nope", "nah", "not now", "later", "아니", "아니요",
      "싫어", "됐어", "괜찮아", "나중")


@dataclass
class Parsed:
    raw: str = ""
    lang: str | None = None
    where: str | None = None
    minutes: int | None = None
    vehicle_kind: str | None = None
    vehicle_height_m: float | None = None
    needs_ev: bool = False
    needs_accessible: bool = False
    wants_cheap: bool = False
    wants_close: bool = False
    budget_per_hour_krw: int | None = None
    yes_no: bool | None = None
    ordinal: int | None = None
    code: str | None = None
    human: bool = False
    gate_issue: bool = False
    cancel: bool = False
    thanks: bool = False
    tags: list[str] = field(default_factory=list)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower().strip()
    text = re.sub(r"[\u200b-\u200f]", "", text)
    text = re.sub(r"\s+", " ", text)
    return text


def detect_lang(text: str) -> str | None:
    if HANGUL.search(text or ""):
        return "ko-KR"
    if re.search(r"[a-z]", (text or "").lower()):
        return "en-US"
    return None


def normalise_lang(tag: str | None) -> str | None:
    """Map a language tag from Conversation Relay to one of our two languages.

    With automatic language detection (``transcriptionLanguage="multi"``, which is
    what this agent runs with so a Korean caller needs no menu), Twilio reports only
    the primary tag: ``"ko"``, not ``"ko-KR"``. An exact comparison would therefore
    drop the caller's language on every multi-language call, so compare the primary
    subtag instead and keep the region we speak.
    """
    if not tag:
        return None
    primary = str(tag).strip().lower().replace("_", "-").split("-")[0]
    if primary == "ko":
        return "ko-KR"
    if primary == "en":
        return "en-US"
    return None


# ---------------------------------------------------------------- numbers
def _en_number(words: list[str]) -> int | float | None:
    total: float = 0.0
    current: float = 0.0
    seen = False
    for w in words:
        if w not in EN_UNITS:
            return None
        value = EN_UNITS[w]
        seen = True
        if value == 0.5:
            current += 0.5
        elif value == 100:
            current = (current or 1) * 100
        else:
            current += value
    if not seen:
        return None
    total += current
    return int(total) if float(total).is_integer() else total


def parse_duration_minutes(text: str) -> int | None:
    t = normalize(text)
    if re.search(r"\bhalf an? hours?\b", t) or "반 시간" in t:
        return 30
    if re.search(r"\b(?:a )?couple (?:of )?hours?\b", t):
        return 120
    if re.search(r"\b(?:a )?few hours?\b", t):
        return 180
    # 1. "2 hours", "2hrs", "45 minutes"
    m = re.search(r"(\d+)\s*(?:hours?|hrs?|h)\b", t)
    if m:
        return int(m.group(1)) * 60
    m = re.search(r"(\d+)\s*(?:minutes?|mins?)\b", t)
    if m:
        return int(m.group(1))
    # 2. "two and a half hours", "an hour and a half", "about three hours"
    m = re.search(r"((?:[a-z]+\s+){0,4})(?:hours?|hrs?)\b", t)
    if m:
        cleaned = re.sub(r"\band\s+(a|an)\s+", "", m.group(1))  # "two and a half"
        words = [w for w in cleaned.split() if w in EN_UNITS]
        tail: list[str] = []
        for word in reversed(words):
            tail.insert(0, word)
        value = _en_number([w for w in tail if w != "half"]) if tail else None
        if value is not None:
            minutes = float(value) * 60
            if "half" in t:
                minutes += 30
            return int(minutes)
    # 3. Korean "두 시간", "한 시간 반", "30분"
    m = re.search(r"(\d+)\s*시간", t)
    if m:
        minutes = int(m.group(1)) * 60
        return minutes + (30 if "반" in t else 0)
    m = re.search(r"(\d+)\s*분", t)
    if m:
        return int(m.group(1))
    m = re.search(r"([한두세네다섯여섯일곱여덟아홉열])\s*시간", t)
    if m:
        minutes = int(KO_UNITS[m.group(1)] * 60)
        return minutes + (30 if "반" in t else 0)
    return None


def parse_code(text: str) -> str | None:
    """A 4-digit hold code, spoken ("four eight two one") or typed ("4821")."""
    t = normalize(text)
    m = re.search(r"\b(\d{4})\b", t)
    if m:
        return m.group(1)
    m = re.search(r"\b(\d)\s*[-,.\s]\s*(\d)\s*[-,.\s]\s*(\d)\s*[-,.\s]\s*(\d)\b", t)
    if m:
        return "".join(m.groups())
    words = re.findall(r"[a-z]+|[영일이삼사오육칠팔구공]", t)
    digits: list[str] = []
    ko = {"영": "0", "공": "0", "일": "1", "이": "2", "삼": "3", "사": "4",
          "오": "5", "육": "6", "칠": "7", "팔": "8", "구": "9"}
    for w in words:
        if w in ko:
            digits.append(ko[w])
        elif w in EN_UNITS and isinstance(EN_UNITS[w], int) and 0 <= EN_UNITS[w] <= 9:
            digits.append(str(int(EN_UNITS[w])))
        else:
            if digits:
                break
    if len(digits) == 4:
        return "".join(digits)
    return None


def parse_height(text: str) -> float | None:
    t = normalize(text)
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:m\b|meters?|metres?|미터)", t)
    if m:
        return float(m.group(1).replace(",", "."))
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:cm\b|센티)", t)
    if m:
        return round(float(m.group(1).replace(",", ".")) / 100, 2)
    return None


def parse_ordinal(text: str) -> int | None:
    t = normalize(text)
    if re.search(r"\b2nd\b|\bsecond\b|두\s*번째|둘째", t):
        return 2
    if re.search(r"\b1st\b|\bfirst\b|첫\s*번째|첫번째", t):
        return 1
    if re.search(r"\b3rd\b|\bthird\b|세\s*번째", t):
        return 3
    return None


def parse_yes_no(text: str) -> bool | None:
    t = normalize(text)
    tokens = re.findall(r"[a-z가-힣]+", t)
    if any(tok in NO for tok in tokens):
        if any(tok in YES for tok in tokens):
            return None
        return False
    if any(tok in YES for tok in tokens):
        return True
    if t.startswith("no ") or t.startswith("아니"):
        return False
    return None


# ---------------------------------------------------------------- features
def parse(text: str) -> Parsed:
    raw = text or ""
    t = normalize(raw)
    p = Parsed(raw=raw, lang=detect_lang(raw))

    p.minutes = parse_duration_minutes(t)
    p.code = parse_code(t)
    p.vehicle_height_m = parse_height(t)
    p.ordinal = parse_ordinal(t)
    p.yes_no = parse_yes_no(t)

    if re.search(r"roof ?box|roof ?rack|루프박스|루프 ?바|캐리어", t):
        p.vehicle_kind = "suv_roofbox"
    elif re.search(r"\bsuv\b|에스유브이|지프|jeep", t):
        p.vehicle_kind = "suv"
    elif re.search(r"\bvan\b|승합|밴|카니발|carnival", t):
        p.vehicle_kind = "van"
    elif re.search(r"\btruck\b|트럭|화물|포터|porter", t):
        p.vehicle_kind = "truck"
    elif re.search(r"\bsedan\b|세단|승용차", t):
        p.vehicle_kind = "sedan"

    if re.search(r"\bev\b|electric|charger|charging|전기차|충전", t):
        p.needs_ev = True
    if re.search(r"disabled|accessible|wheelchair|handicap|장애인|휠체어", t):
        p.needs_accessible = True
    if re.search(r"cheap|cheaper|budget|affordable|싼|저렴|가성비", t):
        p.wants_cheap = True
    if re.search(r"\bclose\b|closest|nearest|walk less|가까|바로 앞|최단", t):
        p.wants_close = True
    if re.search(r"human|person|attendant|operator|staff|manager|사람|직원|상담원|관리인", t):
        p.human = True
    if re.search(r"gate|barrier|boom|차단기|게이트|안 열|안열|막혀|막혔", t):
        p.gate_issue = True
    if re.search(r"cancel|never ?mind|forget it|취소|됐어|괜찮아요", t):
        p.cancel = True
    if re.search(r"thank|thanks|고마|감사", t):
        p.thanks = True

    m = re.search(r"(\d[\d,]*)\s*(?:krw|won|원)", t)
    if m:
        p.budget_per_hour_krw = int(m.group(1).replace(",", ""))

    return p
