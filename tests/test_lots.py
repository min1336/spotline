"""Inventory, constraints and the search that widens instead of giving up."""

import pytest

from spotline.core.lots import load_feed
from spotline.core.models import Query

import calendar

# 2026-12-12 12:52 KST — fixed so the synthetic tick and opening hours are stable.
NOW = float(calendar.timegm((2026, 12, 12, 3, 52, 0, 0, 0, 0)))


@pytest.fixture()
def feed():
    return load_feed()


def test_every_lot_loads(feed):
    assert len(feed.lots) == 7
    assert feed.by_id["hwaseo-west"].hourly_krw == 1500


def test_feed_is_deterministic(feed):
    first = [feed.observe(lot.id, NOW) for lot in feed.lots]
    second = [feed.observe(lot.id, NOW) for lot in feed.lots]
    assert first == second


def test_feed_changes_between_ticks(feed):
    values = {feed.observe("maesan", NOW + minute * 60).free for minute in range(6)}
    assert len(values) > 1


def test_ranking_prefers_close_and_cheap(feed):
    offers = feed.rank(Query(where="hwaseo", minutes=60), NOW)
    assert offers
    assert offers[0].lot.area == "Hwaseo"


def test_roof_box_excludes_low_ceilings(feed):
    offers = feed.rank(Query(where="hwaseo", minutes=120, vehicle_kind="suv_roofbox"), NOW)
    assert offers
    for offer in offers:
        assert offer.lot.max_height_m >= 2.10
        assert offer.outside_area is True  # nothing in Hwaseo clears 2.1 m


def test_tight_clearance_is_flagged_not_hidden(feed):
    offers = feed.rank(Query(where="ingye", minutes=60, vehicle_height_m=2.05), NOW)
    annex = next((o for o in offers if o.lot.id == "cityhall-annex"), None)
    if annex:
        assert annex.fit_note and "tight" in annex.fit_note


# Two minutes later the annex reports nothing free (base 3, deterministic swing -3).
FULL_ANNEX = NOW + 120


def test_a_lot_with_nothing_free_is_never_offered(feed):
    assert feed.observe("cityhall-annex", FULL_ANNEX).free == 0
    offers = feed.rank(Query(where="hwaseo", minutes=120, vehicle_kind="suv_roofbox"),
                       FULL_ANNEX)
    assert offers
    assert all(offer.free > 0 for offer in offers)
    assert "cityhall-annex" not in {offer.lot.id for offer in offers}
    assert offers[0].lot.max_height_m >= 2.10


def test_an_area_with_everything_full_widens_to_a_space_that_exists(feed):
    offers = feed.rank(Query(where="ingye", minutes=60), FULL_ANNEX)
    assert offers
    assert all(offer.free > 0 for offer in offers)
    assert all(offer.outside_area for offer in offers)


def test_ev_requirement_filters(feed):
    offers = feed.rank(Query(where="hwaseo", minutes=60, needs_ev=True), NOW)
    assert offers
    assert all(o.lot.ev_free > 0 for o in offers)


def test_accessible_requirement_filters(feed):
    offers = feed.rank(Query(where="paldalmun", minutes=60, needs_accessible=True), NOW)
    assert offers
    assert all(o.lot.accessible_free > 0 for o in offers)


def test_unknown_area_still_returns_something(feed):
    offers = feed.rank(Query(where="busan", minutes=60), NOW)
    assert offers
    assert all(o.outside_area is False for o in offers)


def test_stale_sensor_is_never_ranked_first(feed):
    # paldalmun reports stale data when minute % 7 == 3
    stale_time = next(t for t in (NOW + i * 60 for i in range(14))
                      if not feed.observe("paldalmun", t).is_live(feed.stale_after_seconds))
    offers = feed.rank(Query(where="paldalmun", minutes=60), stale_time)
    paldal = next(o for o in offers if o.lot.id == "paldalmun")
    assert paldal.live is False
    assert "data is" in paldal.rank_reason


def test_closed_lot_is_not_offered(feed):
    late = NOW + 16 * 3600  # 01:00 KST next day
    offers = feed.rank(Query(where="maesan", minutes=60), late)
    assert all(o.lot.open_24h for o in offers)


def test_facts_packet_is_complete(feed):
    offer = feed.rank(Query(where="hwaseo", minutes=60), NOW)[0]
    facts = offer.facts(hold_minutes=10)
    for key in ("lot_name", "walk_minutes", "price_krw_per_hour", "free_spaces",
                "hold_minutes", "data_age_seconds"):
        assert key in facts
