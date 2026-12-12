"""The model layer: what it may decide, and what it may never override."""

from spotline.brain import Brain, BrainConfig, FakeBrain, _first_json, merge_parsed
from spotline.core.models import CallState
from spotline.core.nlu import parse


def test_first_json_survives_chatter():
    assert _first_json('sure! {"where": "Hwaseo"} hope that helps') == {"where": "Hwaseo"}
    assert _first_json("no json here") is None
    assert _first_json('{"a": {"b": 1}}') == {"a": {"b": 1}}


def test_deterministic_parse_wins_on_digits_and_yes_no():
    base = parse("my code is 4821, yes")
    merged = merge_parsed(base, {"code": "1111", "confirm": False})
    assert merged.code == "4821"
    assert merged.yes_no is True


def test_model_fills_slots_the_rules_could_not_read():
    base = parse("somewhere by the courthouse, for a while")
    assert base.where is None
    merged = merge_parsed(base, {"where": "Paldalmun", "minutes": 120})
    assert merged.where == "Paldalmun"
    assert merged.minutes == 120


def test_model_cannot_override_a_spoken_duration():
    base = parse("two hours")
    merged = merge_parsed(base, {"minutes": 600})
    assert merged.minutes == 120


def test_model_cannot_invent_an_absurd_duration():
    merged = merge_parsed(parse("parking"), {"minutes": 10 ** 6})
    assert merged.minutes is None


def test_model_can_flag_flags_but_not_clear_them():
    base = parse("I need an EV charger")
    merged = merge_parsed(base, {"needs_ev": False, "gate_issue": True})
    assert merged.needs_ev is True
    assert merged.gate_issue is True


def test_choose_becomes_an_ordinal():
    merged = merge_parsed(parse("that one"), {"choose": 2})
    assert merged.ordinal == 2


def test_lang_hint_is_accepted():
    merged = merge_parsed(parse("hello"), {"lang": "ko-KR"})
    assert merged.lang == "ko-KR"


def test_brain_is_off_without_a_key():
    brain = Brain(BrainConfig(provider="anthropic", api_key=""))
    assert brain.enabled is False


async def test_disabled_brain_returns_nothing():
    brain = Brain(BrainConfig(provider="none"))
    state = CallState(call_sid="C", session_id="S", caller_key="k")
    assert await brain.understand("near Hwaseo", state) is None
    assert await brain.phrase(
        type("A", (), {"say": "x", "facts": {}})(), state) is None


async def test_fake_brain_is_scriptable():
    brain = FakeBrain(extra={"where": "Hwaseo"}, reply="Four spaces.")
    state = CallState(call_sid="C", session_id="S", caller_key="k")
    assert await brain.understand("x", state) == {"where": "Hwaseo"}
    assert await brain.phrase(type("A", (), {"say": "x", "facts": {}})(), state) == "Four spaces."


def test_prompts_never_ask_for_unsupported_keys():
    cfg = BrainConfig(provider="anthropic", api_key="k")
    brain = Brain(cfg)
    system = brain._system_phrase("en-US")
    assert "numbers in FACTS" in system
    assert "Two sentences" in system
