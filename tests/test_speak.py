"""What the caller actually hears: numbers as words, codes as digits, no noise."""

import pytest

from spotline.core import speak


@pytest.mark.parametrize("n,words", [
    (0, "zero"), (7, "seven"), (15, "fifteen"), (21, "twenty one"),
    (100, "one hundred"), (1500, "one thousand five hundred"),
    (2000, "two thousand"), (12500, "twelve thousand five hundred"),
])
def test_english_numbers(n, words):
    assert speak.en_number(n) == words


@pytest.mark.parametrize("n,words", [
    (1, "일"), (10, "십"), (15, "십오"), (100, "백"), (1500, "천오백"),
    (2000, "이천"), (30, "삼십"),
])
def test_korean_numbers(n, words):
    assert speak.ko_number(n) == words


def test_codes_are_read_digit_by_digit():
    assert speak.read_code("4821", "en-US") == "four, eight, two, one"
    assert speak.read_code("4801", "en-US") == "four, eight, zero, one"
    assert speak.read_code("4821", "ko-KR") == "사, 팔, 이, 일"


def test_won_and_minutes():
    assert speak.won(1500, "en-US") == "one thousand five hundred won"
    assert speak.won(800, "ko-KR") == "팔백 원"
    assert speak.minutes(10, "en-US") == "ten minutes"
    assert speak.minutes(1, "en-US") == "one minute"


def test_for_tts_strips_markdown_and_symbols():
    out = speak.for_tts("**Great** — there are 4 spaces (I checked).", "en-US")
    assert "*" not in out and "(" not in out
    assert "four" in out


def test_for_tts_never_leaves_a_bare_code():
    # A four digit code typed into a template must not be read as a number.
    out = speak.for_tts("Your code is 4821", "en-US")
    assert "four thousand eight hundred twenty one" in out


def test_for_tts_currency_and_percent():
    assert "one thousand five hundred won" in speak.for_tts("₩1,500 an hour", "en-US")
    assert "percent" in speak.for_tts("20% full", "en-US")


def test_clock_is_spoken_not_coloned():
    # 2026-12-12 12:52 KST
    import calendar

    epoch = calendar.timegm((2026, 12, 12, 3, 52, 0, 0, 0, 0))
    assert speak.clock(epoch, "en-US") == "twelve fifty two in the afternoon"
    assert speak.clock(epoch, "ko-KR") == "열두시 오십이분"


def test_split_keeps_sentences_together():
    chunks = speak.split_for_streaming("One. Two. Three.")
    assert chunks == ["One. Two. Three."]
    long = ("This is a fairly long sentence that keeps going, " * 4).strip()
    parts = speak.split_for_streaming(long, max_chars=90)
    assert len(parts) > 1
    assert all(part.strip() for part in parts)
