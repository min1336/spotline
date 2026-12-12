"""Dialogue policy: what the agent decides, with no model and no phone."""

import pytest

from spotline.core.holds import MemoryHoldBook
from spotline.core.lots import load_feed
from spotline.core.models import CallState
from spotline.core.nlu import parse
from spotline.core.policy import Policy, welcome_greeting

NOW = 1_797_047_520.0


@pytest.fixture()
def policy():
    feed = load_feed()
    book = MemoryHoldBook()
    return Policy(feed, book, hold_minutes=10, clock=lambda: NOW)


@pytest.fixture()
def state():
    return CallState(call_sid="CA1", session_id="VX1", caller_key="caller-1")


def test_first_turn_asks_for_both_missing_slots(policy, state):
    action = policy.respond(state, parse("hi"))
    assert action.kind == "ask"
    assert "?" in action.say


def test_one_breath_request_goes_straight_to_an_offer(policy, state):
    action = policy.respond(state, parse("near Hwaseo, two hours, SUV"))
    assert action.kind == "offer"
    assert action.facts["free_spaces"] >= 0
    assert action.expect == "yesno"


def test_yes_creates_a_hold_with_a_readable_code(policy, state):
    policy.respond(state, parse("near Hwaseo, two hours"))
    action = policy.respond(state, parse("yes please"))
    assert action.kind == "hold"
    assert state.hold is not None
    assert action.facts["hold_code"] == state.hold.code
    for digit in state.hold.code:
        assert int(digit) in action.extra_ints


def test_hold_is_gated_on_availability(policy, state):
    action = policy.respond(state, parse("near Maesan, one hour"))
    assert action.kind == "offer"
    action = policy.respond(state, parse("yes"))
    assert action.kind == "hold"


def test_second_choice_picks_the_second_option(policy, state):
    offer = policy.respond(state, parse("near Hwaseo, two hours"))
    assert offer.kind == "offer"
    assert len(state.offered) >= 2
    second = state.offered[1]
    action = policy.respond(state, parse("the second one"))
    assert action.kind == "hold"
    assert action.facts["lot_name"] == second.lot.name


def test_ordinal_beyond_what_was_offered_is_explained(policy, state):
    policy.respond(state, parse("near Paldalmun, two hours"))
    assert len(state.offered) == 1
    action = policy.respond(state, parse("the second one"))
    assert action.kind == "offer"
    assert state.offered[0].lot.name in action.say


def test_missing_duration_is_asked_for(policy, state):
    action = policy.respond(state, parse("I'm at Paldalmun"))
    assert action.kind == "ask"
    assert state.query.where == "paldalmun"


def test_cancel_releases_the_hold(policy, state):
    policy.respond(state, parse("near Hwaseo, two hours"))
    policy.respond(state, parse("yes"))
    code = state.hold.code
    action = policy.respond(state, parse("never mind, cancel it"))
    assert action.kind == "cancel"
    assert policy.holds.get(code, now=NOW) is None
    assert state.hold is None


def test_gate_trouble_then_yes_transfers(policy, state):
    policy.respond(state, parse("near Hwaseo, two hours"))
    policy.respond(state, parse("yes"))
    trouble = policy.respond(state, parse("the barrier won't open"))
    assert trouble.kind == "trouble"
    assert trouble.facts["hold_code"] == state.hold.code
    transfer = policy.respond(state, parse("yes please"))
    assert transfer.kind == "transfer"
    assert transfer.handoff == "gate-trouble"


def test_asking_for_a_person_transfers_immediately(policy, state):
    action = policy.respond(state, parse("let me talk to a person"))
    assert action.kind == "transfer"


def test_thanks_ends_the_call(policy, state):
    policy.respond(state, parse("near Hwaseo, two hours"))
    action = policy.respond(state, parse("thanks, that's all"))
    assert action.kind == "exit"
    assert action.end_after is True


def test_known_code_is_read_back(policy, state):
    policy.respond(state, parse("near Hwaseo, two hours"))
    policy.respond(state, parse("yes"))
    code = state.hold.code
    fresh = CallState(call_sid="CA2", session_id="VX2", caller_key="caller-2")
    action = policy.respond(fresh, parse(f"my code is {code}"))
    assert action.kind == "hold_again"
    assert action.facts["hold_code"] == code


def test_unknown_code_is_not_invented(policy, state):
    policy.respond(state, parse("near Hwaseo, two hours"))
    action = policy.respond(state, parse("my code is 1111"))
    assert action.kind == "hold_missing"


def test_roof_box_widens_the_search_instead_of_refusing(policy, state):
    action = policy.respond(state, parse("Hwaseo, two hours, SUV with a roof box"))
    assert action.kind == "offer"
    assert action.facts["outside_area"] is True
    assert "Nothing in" in action.say


def test_roof_box_at_a_full_lot_still_ends_in_a_hold():
    """Regression: the flagship demo looped when the widened lot had 0 free.

    The offer named a lot with nothing free, the hold could not be created, the
    policy re-offered the same lot, and the caller heard "want me to hold it?"
    forever. Two minutes after NOW the annex reports zero spaces.
    """
    full = NOW + 120
    policy = Policy(load_feed(), MemoryHoldBook(), hold_minutes=10, clock=lambda: full)
    state = CallState(call_sid="CA2", session_id="VX2", caller_key="caller-2")
    offer = policy.respond(state, parse("Hwaseo, two hours, SUV with a roof box"))
    assert offer.kind == "offer"
    assert "cityhall-annex" not in {o.lot.id for o in state.offered}
    action = policy.respond(state, parse("yes please"))
    assert action.kind == "hold"
    assert state.hold is not None
    assert action.facts["free_spaces"] > 0


def test_a_space_that_fills_before_the_yes_offers_another_lot():
    """If the last space goes elsewhere, say so once and offer a different lot."""
    feed = load_feed()
    book = MemoryHoldBook()
    policy = Policy(feed, book, hold_minutes=10, clock=lambda: NOW)
    state = CallState(call_sid="CA3", session_id="VX3", caller_key="caller-3")
    policy.respond(state, parse("near Maesan, one hour"))
    first = state.offered[0]
    for _ in range(first.free):
        book.create(lot_id=first.lot.id, lot_name=first.lot.name, caller_key="someone-else",
                    minutes=10, available=first.free, now=NOW)
    action = policy.respond(state, parse("yes"))
    assert action.kind == "offer"
    assert action.facts["lot_name"] != first.lot.name


def test_korean_caller_gets_korean(policy, state):
    action = policy.respond(state, parse("화서역 근처에 두 시간 주차할 건데요"))
    assert action.kind == "offer"
    assert state.lang == "ko-KR"
    assert "잡아드릴까요" in action.say


def test_welcome_greeting_uses_live_numbers():
    feed = load_feed()
    greeting = welcome_greeting(feed, now=NOW)
    assert "spaces at" in greeting
    assert "Where are you headed" in greeting


def test_returning_caller_greeting_mentions_the_hold(policy, state):
    policy.respond(state, parse("near Hwaseo, two hours"))
    policy.respond(state, parse("yes"))
    hold = state.hold
    greeting = welcome_greeting(load_feed(), now=NOW, returning=hold)
    assert "Welcome back" in greeting
    assert hold.lot_name in greeting


def test_every_template_survives_its_own_guard(policy, state):
    """A template that fails the fact guard is a bug; this sweeps the main paths."""
    from spotline.core import guard, speak

    turns = [
        "hi", "near Hwaseo", "two hours", "yes", "the barrier won't open",
        "a person please", "cancel that", "thanks",
    ]
    for text in turns:
        for lang in ("en-US", "ko-KR"):
            st = CallState(call_sid="C", session_id="S", caller_key="k", lang=lang)
            policy2 = Policy(load_feed(), MemoryHoldBook(), hold_minutes=10, clock=lambda: NOW)
            for turn in turns:
                action = policy2.respond(st, parse(turn, ) if lang == "en-US"
                                         else parse(_ko(turn)))
                spoken = speak.for_tts(action.say, lang)
                verdict = guard.check(spoken, action.facts, action.extra_ints, action.names)
                assert verdict.ok, f"{lang} / {turn!r} -> {action.kind}: {verdict.reason} :: {spoken}"


def _ko(text: str) -> str:
    table = {
        "hi": "안녕하세요", "near Hwaseo": "화서역 근처요", "two hours": "두 시간이요",
        "yes": "네", "the barrier won't open": "차단기가 안 열려요",
        "a person please": "상담원 연결해 주세요", "cancel that": "취소할게요",
        "thanks": "감사합니다",
    }
    return table.get(text, text)
