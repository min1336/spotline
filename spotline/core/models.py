"""Data types shared by the agent core.

Nothing in ``spotline/core`` imports a web framework, an LLM SDK or the network:
the dialogue can be replayed, unit-tested and debated without a phone line. That
is the point of the package — see ARCHITECTURE.md §"Why the kernel is deterministic".
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass(frozen=True)
class Lot:
    id: str
    name: str
    area: str
    type: str
    capacity: int
    base_free: int
    hourly_krw: int
    walk_seconds: int
    max_height_m: float
    ev_free: int = 0
    accessible_free: int = 0
    open_24h: bool = True
    hours: str = "24 hours"
    operator_line: str = ""

    @property
    def walk_min(self) -> int:
        return max(1, round(self.walk_seconds / 60))


@dataclass
class Query:
    """What the caller wants. Every field is optional: callers rarely say it all."""

    where: str | None = None
    minutes: int | None = None
    vehicle_height_m: float | None = None
    vehicle_kind: str | None = None
    needs_ev: bool = False
    needs_accessible: bool = False
    budget_per_hour_krw: int | None = None
    wants_cheap: bool = False
    wants_close: bool = False

    def missing_required(self) -> list[str]:
        missing = []
        if not self.where:
            missing.append("where")
        if self.minutes is None:
            missing.append("minutes")
        return missing


@dataclass
class Offer:
    """One ranked option, with the numbers the caller will hear."""

    lot: Lot
    free: int
    observed_seconds_ago: int
    live: bool
    fit_note: str | None = None
    rank_reason: str = ""
    outside_area: bool = False

    def facts(self, hold_minutes: int) -> dict[str, Any]:
        return {
            "lot_name": self.lot.name,
            "lot_area": self.lot.area,
            "walk_minutes": self.lot.walk_min,
            "price_krw_per_hour": self.lot.hourly_krw,
            "free_spaces": self.free,
            "clearance_m": self.lot.max_height_m,
            "hours": "24 hours" if self.lot.open_24h else self.lot.hours,
            "hold_minutes": hold_minutes,
            "data_age_seconds": self.observed_seconds_ago,
            "data_is_live": self.live,
            "ev_free": self.lot.ev_free,
            "accessible_free": self.lot.accessible_free,
            "outside_area": self.outside_area,
        }


@dataclass
class Hold:
    code: str
    lot_id: str
    lot_name: str
    caller_key: str
    created_at: float
    expires_at: float
    minutes: int

    @property
    def seconds_left(self) -> int:
        return max(0, int(self.expires_at - self.created_at))


@dataclass
class Turn:
    """One caller utterance and the agent's answer, kept for phrasing context."""

    role: str
    text: str


@dataclass
class CallState:
    call_sid: str
    session_id: str
    caller_key: str
    lang: str = "en-US"
    turns: list[Turn] = field(default_factory=list)
    query: Query = field(default_factory=Query)
    offered: list[Offer] = field(default_factory=list)
    hold: Hold | None = None
    strike: int = 0
    stage: str = "greet"
    flags: dict[str, Any] = field(default_factory=dict)

    def remember(self, role: str, text: str, keep: int = 8) -> None:
        self.turns.append(Turn(role, text))
        if len(self.turns) > keep:
            del self.turns[: len(self.turns) - keep]

    def transcript(self) -> str:
        return "\n".join(f"{t.role}: {t.text}" for t in self.turns)


def to_jsonable(obj: Any) -> Any:
    if hasattr(obj, "__dataclass_fields__"):
        return asdict(obj)
    return obj
