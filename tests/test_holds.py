"""Holds: the one thing the agent changes in the world."""

import pytest

from spotline.core.holds import HoldError, MemoryHoldBook
from spotline.store import SqliteStore


@pytest.fixture(params=["memory", "sqlite"])
def book(request):
    if request.param == "memory":
        yield MemoryHoldBook()
    else:
        yield SqliteStore(":memory:")


def _create(book, available=5, minutes=10, now=1_000_000.0, caller="c1", lot="hwaseo-west"):
    return book.create(lot_id=lot, lot_name="Hwaseo Station West", caller_key=caller,
                       minutes=minutes, available=available, now=now)


def test_hold_is_four_digits_and_found_by_code(book):
    hold = _create(book)
    assert len(hold.code) == 4 and hold.code.isdigit()
    assert book.get(hold.code, now=1_000_001.0) is not None


def test_codes_are_unique(book):
    codes = {_create(book, available=50, lot=f"lot{i}").code for i in range(30)}
    assert len(codes) == 30


def test_no_space_no_hold(book):
    with pytest.raises(HoldError):
        _create(book, available=0)


def test_holds_are_counted_against_availability(book):
    _create(book, available=1)
    with pytest.raises(HoldError):
        _create(book, available=1)


def test_hold_expires(book):
    hold = _create(book, minutes=10, now=1_000_000.0)
    assert book.get(hold.code, now=1_000_599.0) is not None
    assert book.get(hold.code, now=1_000_601.0) is None


def test_release_frees_the_space(book):
    hold = _create(book, available=1)
    assert book.release(hold.code) is True
    assert book.get(hold.code) is None
    _create(book, available=1)  # the space can be held again


def test_active_lookup_by_caller(book):
    _create(book, caller="abc", now=1_000_000.0)
    assert len(book.active_for_callers("abc", now=1_000_001.0)) == 1
    assert book.active_for_callers("nobody", now=1_000_001.0) == []


def test_unknown_code_is_none(book):
    assert book.get("0000") is None


def test_caller_key_is_hashed_and_stable():
    store = SqliteStore(":memory:", pepper="test-pepper")
    first = store.caller_key("+15550100222")
    assert first == store.caller_key("+15550100222")
    assert "821055981336" not in first
    assert len(first) == 32
    assert store.caller_key("") == "anonymous"


def test_caller_memory_counts_calls():
    store = SqliteStore(":memory:")
    key = store.caller_key("+15550100222")
    assert store.note_call(key) == 1
    assert store.note_call(key) == 2
    store.remember_lot(key, "Hwaseo Station West")
    assert store.last_lot(key) == "Hwaseo Station West"
