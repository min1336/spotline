"""Parking inventory, a synthetic occupancy feed, and deterministic ranking.

The demo must never invent a space. Everything the agent says about availability
comes from :class:`Offer` values produced here, and the phrasing layer is checked
against them (see ``spotline/core/guard.py``).

The feed is synthetic on purpose: this repository is public and a real operator's
occupancy data is not ours to publish. ``SyntheticFeed`` implements the same
protocol as a live feed (``observe(lot_id, now) -> Observation``); swap the class
and nothing else changes.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .models import Lot, Offer, Query

DEFAULT_DATA = Path(__file__).resolve().parents[2] / "data" / "lots.json"

# Korean and English spellings a caller might actually say.
AREA_ALIASES: dict[str, tuple[str, ...]] = {
    "hwaseo": ("hwaseo", "화서", "화서역", "화서동"),
    "paldalmun": ("paldalmun", "팔달문", "팔달", "장안문"),
    "ingye": ("ingye", "인계", "인계동", "city hall", "시청"),
    "maesan": ("maesan", "매산", "매산동", "market", "시장"),
    "suwon stn": ("suwon station", "suwon stn", "수원역", "역", "station"),
}
# Order matters: more specific areas are tested first ("suwon station" beats bare "station").
_AREA_ORDER = ("hwaseo", "paldalmun", "ingye", "maesan", "suwon stn")

VEHICLE_HEIGHTS = {
    "sedan": 1.55,
    "suv": 1.80,
    "suv_roofbox": 2.10,
    "van": 2.20,
    "truck": 2.60,
}


@dataclass(frozen=True)
class Observation:
    lot_id: str
    free: int
    observed_seconds_ago: int

    def is_live(self, stale_after_seconds: int) -> bool:
        return self.observed_seconds_ago <= stale_after_seconds


class SyntheticFeed:
    """Deterministic, minute-granular occupancy.

    Same lot + same minute => same number, in every process, on every machine.
    That makes the demo reproducible and the ranking tests stable.
    """

    def __init__(self, data_path: str | Path = DEFAULT_DATA) -> None:
        raw = json.loads(Path(data_path).read_text(encoding="utf-8"))
        self.lots: list[Lot] = [Lot(**row) for row in raw["lots"]]
        self.by_id = {lot.id: lot for lot in self.lots}
        feed = raw.get("_feed", {})
        self.tick_seconds = int(feed.get("tick_seconds", 60))
        self.stale_after_seconds = int(feed.get("stale_after_seconds", 120))

    # -- feed protocol -----------------------------------------------------
    def observe(self, lot_id: str, now: float) -> Observation:
        lot = self.by_id[lot_id]
        minute = int(now // self.tick_seconds)

        if lot_id == "paldalmun" and minute % 7 == 3:
            # A sensor that stops reporting: the agent must say so instead of guessing.
            return Observation(lot_id, lot.base_free, self.stale_after_seconds + 300)

        noise = _hash_int(f"{lot_id}:{minute}")
        swing = (noise % 11) - 5
        free = max(0, min(lot.capacity, lot.base_free + swing))
        age = 5 + (noise >> 8) % 55
        return Observation(lot_id, free, age)

    # -- queries -----------------------------------------------------------
    def match_area(self, said: str | None) -> str | None:
        if not said:
            return None
        text = said.lower().strip()
        for area in _AREA_ORDER:
            for alias in AREA_ALIASES[area]:
                if alias in text:
                    return area
        return None

    def candidates(self, query: Query) -> list[Lot]:
        area = self.match_area(query.where)
        lots = [lot for lot in self.lots if area is None or lot.area.lower() == area]
        if not lots:
            lots = list(self.lots)
        return lots

    def rank(self, query: Query, now: float) -> list[Offer]:
        """Return offers, best first. Constraints hard-filter; preferences re-score.

        A lot with nothing free is not an offer. Offering one ends in a hold that
        cannot be created, so the caller says yes and hears "there is a space"
        again — the agent lying by accident. Zero-free lots are dropped here, and
        when none of the named area's lots remain, the honest answer is the
        callback offer (``offer_none``), not a space that does not exist.

        If nothing in the area the caller named *fits their car*, the search
        widens instead of saying no: a roof box that is too tall for Hwaseo West
        should send them eight minutes down the road, not home.
        """
        ranked = _with_space(self._rank_pool(self.candidates(query), query, now))
        if ranked:
            return ranked
        if query.where:
            widened = _with_space(self._rank_pool(self.lots, query, now))
            for offer in widened:
                offer.outside_area = True
            return widened
        return []

    def _rank_pool(self, lots: list[Lot], query: Query, now: float) -> list[Offer]:
        offers: list[Offer] = []
        for lot in lots:
            obs = self.observe(lot.id, now)
            live = obs.is_live(self.stale_after_seconds)
            note = self._fit_note(lot, query)
            if note is not None and note.startswith("!"):
                continue  # hard constraint failed
            if _closed_now(lot, now):
                continue
            offers.append(
                Offer(
                    lot=lot,
                    free=obs.free,
                    observed_seconds_ago=obs.observed_seconds_ago,
                    live=live,
                    fit_note=None if note is None else note.lstrip("~"),
                )
            )

        if not offers:
            return []

        scored = [(self._score(offer, query), offer) for offer in offers]
        scored.sort(key=lambda pair: (pair[0], pair[1].lot.id))
        ranked = [offer for _, offer in scored]
        _annotate(ranked)
        return ranked

    # -- internals ---------------------------------------------------------
    @staticmethod
    def _fit_note(lot: Lot, query: Query) -> str | None:
        """Return "!reason" for a hard fail, "~reason" for a soft note, or None."""
        if query.needs_ev and lot.ev_free <= 0:
            return "!no charger"
        if query.needs_accessible and lot.accessible_free <= 0:
            return "!no accessible bay"
        height = query.vehicle_height_m
        if height is None and query.vehicle_kind:
            height = VEHICLE_HEIGHTS.get(query.vehicle_kind)
        if height is not None and height > lot.max_height_m:
            return "!clears only %.2f m" % lot.max_height_m
        if height is not None and lot.max_height_m - height < 0.1:
            return "~tight for a %.1f m roof" % height
        return None

    @staticmethod
    def _score(offer: Offer, query: Query) -> float:
        lot = offer.lot
        walk = lot.walk_min
        price = lot.hourly_krw / 1000.0
        score = walk * 1.0 + price * 1.2
        if not offer.live:
            score += 2.5  # never lead with stale data
        if offer.free <= 0:
            score += 4.0  # belt and braces: rank() drops these, but _rank_pool does not
        if query.wants_cheap:
            score += price * 1.5
        if query.wants_close:
            score += walk * 1.5
        if query.budget_per_hour_krw and lot.hourly_krw > query.budget_per_hour_krw:
            score += 3.0
        return round(score, 3)


def _with_space(offers: list[Offer]) -> list[Offer]:
    """Only spaces that could actually be held, in the order they were ranked."""
    return [offer for offer in offers if offer.free > 0]


def _annotate(offers: list[Offer]) -> None:
    closest = min(offers, key=lambda o: o.lot.walk_seconds)
    cheapest = min(offers, key=lambda o: o.lot.hourly_krw)
    for i, offer in enumerate(offers[:2]):
        bits = []
        if offer is closest:
            bits.append("closest")
        if offer is cheapest:
            bits.append("cheapest")
        if not offer.live:
            bits.append("data is %d seconds old" % offer.observed_seconds_ago)
        if offer.free <= 2:
            bits.append("only %d left" % offer.free)
        offer.rank_reason = ", ".join(bits)


def _closed_now(lot: Lot, now: float) -> bool:
    if lot.open_24h:
        return False
    try:
        start, end = lot.hours.split("-")
        sh, sm = (int(x) for x in start.split(":"))
        eh, em = (int(x) for x in end.split(":"))
    except ValueError:
        return False
    t = _local_hour_fraction(now)
    return not (sh + sm / 60 <= t <= eh + em / 60)


def _local_hour_fraction(now: float) -> float:
    # Korea Standard Time, no DST. The product is sold in one timezone.
    seconds = (now + 9 * 3600) % 86400
    return seconds / 3600.0


def _hash_int(key: str) -> int:
    return int(hashlib.sha256(key.encode()).hexdigest()[:12], 16)


def load_feed(data_path: str | Path = DEFAULT_DATA) -> SyntheticFeed:
    return SyntheticFeed(data_path)


def summarize(offers: Iterable[Offer]) -> str:
    parts = []
    for offer in offers:
        parts.append(
            f"{offer.lot.name} ({offer.free} free, {offer.lot.walk_min} min walk, "
            f"{offer.lot.hourly_krw} KRW/h, {'live' if offer.live else 'stale'})"
        )
    return "; ".join(parts) if parts else "nothing"


