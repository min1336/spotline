"""The guard is the promise: no number a caller hears was invented."""

import pytest

from spotline.core import guard

FACTS = {
    "lot_name": "Hwaseo Station West",
    "walk_minutes": 3,
    "price_krw_per_hour": 1500,
    "free_spaces": 4,
    "hold_minutes": 10,
    "clearance_m": 2.0,
}


@pytest.mark.parametrize("text,values", [
    ("4 spaces", {4}),
    ("four spaces", {4}),
    ("one thousand five hundred won", {1500}),
    ("1,500 won", {1500}),
    ("2.0 metres", {2, 0}),
    ("천오백 원", {1500}),
    ("two hours", {2}),
])
def test_ints_in(text, values):
    assert guard.ints_in(text) == values


@pytest.mark.parametrize("text,values", [
    ("four, eight, two, one", {4, 8, 2, 1}),
    ("six, three, zero, five", {6, 3, 0, 5}),
])
def test_codes_do_not_add_up(text, values):
    # Read aloud, digits must never be summed into one number.
    assert guard.ints_in(text) == values


def test_invented_number_is_caught():
    verdict = guard.check("There are nine spaces left, two minutes away.", FACTS)
    assert not verdict.ok
    assert 9 in verdict.bad_ints


def test_true_statement_passes():
    verdict = guard.check("Four spaces at Hwaseo Station West, three minutes away, "
                          "fifteen hundred won an hour.", FACTS)
    assert verdict.ok, verdict.reason


def test_extra_ints_allow_a_read_aloud_code():
    verdict = guard.check("Your code is four, eight, two, one.", FACTS,
                          extra_ints=(4, 8, 2, 1))
    assert verdict.ok


def test_invented_lot_name_is_caught():
    verdict = guard.check("Try Seorak Tower instead.", FACTS,
                          allowed_names=("Hwaseo Station West",))
    assert not verdict.ok
    assert verdict.bad_names


def test_known_lot_name_passes():
    verdict = guard.check("Hwaseo Station West has four spaces.", FACTS,
                          allowed_names=("Hwaseo Station West",))
    assert verdict.ok, verdict.reason


def test_empty_reply_passes_trivially():
    assert guard.check("", FACTS).ok


def test_allowed_set_is_derived_from_facts_not_written_by_hand():
    allowed = guard.allowed_ints(FACTS)
    assert {4, 3, 1500, 10, 2, 0} <= allowed
