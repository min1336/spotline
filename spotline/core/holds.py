"""Short holds on a real space, and the code that opens the barrier.

A hold is the only thing this agent *changes in the world*, so it is the part that
must not be sloppy: one code per hold, unique among live holds, expiring on a
timer, and never handed out when the lot has no space left. The protocol here is
implemented twice on purpose — in memory for the dialogue tests, and in SQLite for
a process that restarts mid-shift.
"""

from __future__ import annotations

import random
import time
from typing import Protocol

from .models import Hold

CODE_LOW = 1000
CODE_HIGH = 9999


class HoldError(Exception):
    """Raised when a hold cannot be granted. The caller hears a template, not a code."""


class HoldBook(Protocol):
    def create(self, *, lot_id: str, lot_name: str, caller_key: str, minutes: int,
               available: int, now: float | None = None) -> Hold: ...

    def get(self, code: str, now: float | None = None) -> Hold | None: ...

    def release(self, code: str) -> bool: ...

    def active_for_callers(self, caller_key: str, now: float | None = None) -> list[Hold]: ...


def choose_code(rng: random.Random | None = None) -> str:
    rng = rng or random.SystemRandom()
    return str(rng.randint(CODE_LOW, CODE_HIGH))


class MemoryHoldBook:
    """In-process holds. Correct for one worker; used by the tests and by the simulator."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self._holds: dict[str, Hold] = {}
        self._rng = rng or random.Random(7)

    def _sweep(self, now: float) -> None:
        for code in [c for c, h in self._holds.items() if h.expires_at <= now]:
            del self._holds[code]

    def create(self, *, lot_id: str, lot_name: str, caller_key: str, minutes: int,
               available: int, now: float | None = None) -> Hold:
        now = time.time() if now is None else now
        self._sweep(now)
        active = sum(1 for h in self._holds.values() if h.lot_id == lot_id)
        if available - active <= 0:
            raise HoldError("no space left to hold")
        code = choose_code(self._rng)
        for _ in range(200):
            if code not in self._holds:
                break
            code = choose_code(self._rng)
        else:
            raise HoldError("could not allocate a unique code")
        hold = Hold(
            code=code,
            lot_id=lot_id,
            lot_name=lot_name,
            caller_key=caller_key,
            created_at=now,
            expires_at=now + minutes * 60,
            minutes=minutes,
        )
        self._holds[code] = hold
        return hold

    def get(self, code: str, now: float | None = None) -> Hold | None:
        now = time.time() if now is None else now
        self._sweep(now)
        return self._holds.get(str(code).strip())

    def release(self, code: str) -> bool:
        return self._holds.pop(str(code).strip(), None) is not None

    def active_for_callers(self, caller_key: str, now: float | None = None) -> list[Hold]:
        now = time.time() if now is None else now
        self._sweep(now)
        return [h for h in self._holds.values() if h.caller_key == caller_key]
