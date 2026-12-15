"""Deterministic understanding: the rescue path must be right without any model."""

import pytest

from spotline.core.nlu import (detect_lang, normalise_lang, parse, parse_code,
                               parse_duration_minutes, parse_height, parse_ordinal,
                               parse_yes_no)


@pytest.mark.parametrize("text,minutes", [
    ("about two hours", 120),
    ("2 hours", 120),
    ("2hrs", 120),
    ("for three hours please", 180),
    ("an hour", 60),
    ("an hour and a half", 90),
    ("two and a half hours", 150),
    ("half an hour", 30),
    ("45 minutes", 45),
    ("90 min", 90),
    ("두 시간", 120),
    ("한 시간 반", 90),
    ("30분", 30),
    ("세 시간", 180),
])
def test_durations(text, minutes):
    assert parse_duration_minutes(text) == minutes


@pytest.mark.parametrize("text", ["I need parking", "where is it", ""])
def test_no_duration_invented(text):
    assert parse_duration_minutes(text) is None


def test_height_is_not_read_as_minutes():
    # "2.1 m" must never become "1 minute".
    assert parse_duration_minutes("my roof box is 2.1 m") is None
    assert parse_height("my roof box is 2.1 m") == 2.1
    assert parse_height("about 210 cm") == 2.1


@pytest.mark.parametrize("text,code", [
    ("4 8 2 1", "4821"),
    ("four eight two one", "4821"),
    ("4821", "4821"),
    ("사 팔 이 일", "4821"),
    ("my code is four, eight, two, one", "4821"),
])
def test_codes(text, code):
    assert parse_code(text) == code


def test_code_needs_four_digits():
    assert parse_code("I have two kids") is None


@pytest.mark.parametrize("text,value", [
    ("yes please", True), ("yeah", True), ("sure", True), ("no thanks", False),
    ("nope", False), ("네", True), ("아니요", False), ("I don't know", None),
])
def test_yes_no(text, value):
    assert parse_yes_no(text) == value


def test_ordinals():
    assert parse_ordinal("the second one") == 2
    assert parse_ordinal("first") == 1
    assert parse_ordinal("두 번째") == 2
    assert parse_ordinal("either") is None


def test_language_detection():
    assert detect_lang("화서역 근처요") == "ko-KR"
    assert detect_lang("near Hwaseo") == "en-US"
    assert detect_lang("4821") is None


def test_vehicle_and_needs():
    parsed = parse("I have an SUV with a roof box and I need a charger")
    assert parsed.vehicle_kind == "suv_roofbox"
    assert parsed.needs_ev is True
    assert parse("루프박스 있는 차예요").vehicle_kind == "suv_roofbox"
    assert parse("disabled bay please").needs_accessible is True
    assert parse("cheapest one").wants_cheap is True


def test_gate_and_human_intents():
    assert parse("the barrier won't open").gate_issue is True
    assert parse("차단기가 안 열려요").gate_issue is True
    assert parse("let me talk to a person").human is True
    assert parse("상담원 연결해 주세요").human is True


def test_place_words_are_found_by_the_feed():
    from spotline.core.lots import load_feed

    feed = load_feed()
    assert feed.match_area("I'm at Hwaseo station") == "hwaseo"
    assert feed.match_area("화서역") == "hwaseo"
    assert feed.match_area("수원역 근처") == "suwon stn"
    assert feed.match_area("nowhere in particular") is None


@pytest.mark.parametrize("tag,expected", [
    ("ko", "ko-KR"),          # what Twilio sends in multi-language mode
    ("ko-KR", "ko-KR"),
    ("KO", "ko-KR"),
    ("ko_KR", "ko-KR"),
    ("en", "en-US"),
    ("en-GB", "en-US"),
    ("fr-FR", None),
    ("", None),
    (None, None),
])
def test_normalise_lang_keeps_two_languages_and_drops_the_rest(tag, expected):
    assert normalise_lang(tag) == expected
