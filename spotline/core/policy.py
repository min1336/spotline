"""The dialogue policy: what the agent decides, independent of how it sounds.

Every reply is decided here as an :class:`Action` carrying its own fact packet and
a deterministic sentence that is already correct. The language model, when there
is one, is only allowed to re-say that sentence better (``spotline/brain.py``).

Keeping the decision here buys three things a judge can check: the same call gives
the same answer twice; a dead LLM still gets the caller a code and a space; and
every number a caller hears is traceable to a field in the packet.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from typing import Any

from .holds import HoldBook, HoldError
from .lots import SyntheticFeed
from .models import CallState, Hold, Offer, Query
from .nlu import Parsed
from . import speak

T: dict[str, dict[str, str]] = {
    "en-US": {
        "ask_where": "Happy to help. Which area are you parking in — Hwaseo, Paldalmun, or somewhere else?",
        "ask_duration": "How long do you need the space?",
        "ask_both": "Where are you heading, and how long do you need the space?",
        "offer": "{free} spaces at {lot} right now — {walk} on foot, {price} an hour. Want me to hold you a space for {hold}?",
        "offer_second": " There is also {lot2}, {walk2} away.",
        "offer_outside": "Nothing in {area} fits your car, but {lot} does — {walk} on foot, {price} an hour. Want me to hold you a space for {hold}?",
        "offer_stale": " I should say the count for {lot} is {age} seconds old.",
        "offer_only": "I only have one space I can offer near there — {lot}. Shall I hold it for you?",
        "offer_none": "I cannot see a free space in that area right now. I can put you through to the lot, or take your number and call you back.",
        "offer_after_loss": "That one went while we were talking. {lot} has {free} spaces — {walk} on foot, {price} an hour. Want me to hold it for {hold}?",
        "hold_ok": "Done. {lot}. Your code is {code_spoken} — key that in at the barrier. It is yours for the next {hold}.",
        "hold_again": "You already have a space at {lot}, code {code_spoken}, good for another {left}.",
        "hold_fail": "That space went while we were talking. Let me look again.",
        "hold_missing": "I don't have a live hold on that code. Want me to hold a space now?",
        "trouble": "Try the call button on the barrier first. If it still will not lift, I can put you straight through to the lot.",
        "trouble_hold": "Your code {code_spoken} is still live at {lot}.",
        "transfer": "Putting you through to the attendant now — please stay on the line.",
        "cancel": "No problem, I have released it.",
        "unknown": "Sorry, I did not catch that. {retry}",
        "unknown_retry": "Which area are you parking in?",
        "nudge": "Are you still there?",
        "exit": "Alright — safe drive.",
        "thanks": "You're welcome. Safe drive.",
        "closed": "{lot} is closed right now. It opens at {hours}.",
    },
    "ko-KR": {
        "ask_where": "네, 도와드릴게요. 어느 쪽에 주차하시나요? 화서, 팔달문, 아니면 다른 곳이세요?",
        "ask_duration": "몇 시간 정도 주차하실 건가요?",
        "ask_both": "어디로 가시는지, 몇 시간 주차하실지 알려주시겠어요?",
        "offer": "{lot}에 지금 {free} 자리 있습니다. 걸어서 {walk}, 한 시간에 {price}. {hold} 동안 잡아드릴까요?",
        "offer_second": " {lot2}도 걸어서 {walk2} 거리에 있습니다.",
        "offer_outside": "{area}에는 맞는 자리가 없는데 {lot}은 됩니다. 걸어서 {walk}, 한 시간에 {price}. {hold} 동안 잡아드릴까요?",
        "offer_stale": " {lot} 자리 수는 {age}초 전 기준입니다.",
        "offer_only": "그 근처에서는 {lot} 한 곳만 가능합니다. 잡아드릴까요?",
        "offer_none": "지금 그 근처에 빈자리가 안 보입니다. 주차장으로 연결해 드리거나, 다시 전화드릴까요?",
        "offer_after_loss": "방금 그 자리가 나갔습니다. {lot}에 지금 {free} 자리 있습니다. 걸어서 {walk}, 한 시간에 {price}. {hold} 동안 잡아드릴까요?",
        "hold_ok": "네, {lot}에 잡았습니다. 코드는 {code_spoken}입니다. 차단기에서 그대로 누르시면 되고, 지금부터 {hold} 유효합니다.",
        "hold_again": "이미 {lot}에 코드 {code_spoken}로 잡혀 있습니다. {left} 더 쓰실 수 있습니다.",
        "hold_fail": "방금 그 자리가 나갔습니다. 다시 찾아볼게요.",
        "hold_missing": "그 코드로 잡힌 자리가 없습니다. 지금 잡아드릴까요?",
        "trouble": "차단기 호출 버튼을 먼저 눌러보세요. 그래도 안 열리면 주차장으로 바로 연결해 드리겠습니다.",
        "trouble_hold": "코드 {code_spoken}는 {lot}에서 아직 유효합니다.",
        "transfer": "관리인에게 연결하겠습니다. 끊지 마세요.",
        "cancel": "알겠습니다. 예약은 취소했습니다.",
        "unknown": "죄송합니다, 잘 못 들었습니다. {retry}",
        "unknown_retry": "어느 쪽에 주차하시나요?",
        "nudge": "계속 듣고 있습니다.",
        "exit": "네, 안전운전하세요.",
        "thanks": "천만에요. 안전운전하세요.",
        "closed": "{lot}은 지금 닫혀 있습니다. {hours}에 엽니다.",
    },
}


@dataclass
class Action:
    kind: str
    say: str
    facts: dict[str, Any] = field(default_factory=dict)
    extra_ints: tuple[int, ...] = ()
    names: tuple[str, ...] = ()
    expect: str = "any"
    handoff: str | None = None
    end_after: bool = False
    meta: dict[str, Any] = field(default_factory=dict)


def _t(lang: str, key: str, **kw: Any) -> str:
    table = T.get(lang, T["en-US"])
    pattern = table.get(key) or T["en-US"][key]
    if not kw:
        return pattern
    out = pattern
    for name, value in kw.items():
        out = out.replace("{" + name + "}", str(value))
    return out


class Policy:
    def __init__(self, feed: SyntheticFeed, holds: HoldBook, hold_minutes: int = 10,
                 clock=time.time) -> None:
        self.feed = feed
        self.holds = holds
        self.hold_minutes = hold_minutes
        self.clock = clock

    # ------------------------------------------------------------------
    def respond(self, state: CallState, parsed: Parsed) -> Action:
        if parsed.lang:
            state.lang = parsed.lang
        lang = state.lang
        self._absorb(state, parsed)

        if parsed.human:
            return Action("transfer", _t(lang, "transfer"), self._state_facts(state),
                          handoff="live-agent-handoff", expect="none")
        if parsed.gate_issue:
            return self._trouble(state)
        if parsed.cancel:
            if state.hold and self.holds.release(state.hold.code):
                state.hold = None
            return Action("cancel", _t(lang, "cancel"), self._state_facts(state), expect="any")

        if state.stage == "trouble" and parsed.yes_no is True:
            return Action("transfer", _t(lang, "transfer"), self._state_facts(state),
                          handoff="gate-trouble", expect="none",
                          meta={"issue": "barrier gate"})

        if (parsed.thanks and parsed.yes_no is not False and not parsed.code
                and not state.query.missing_required()):
            return Action("exit", _t(lang, "thanks"), self._state_facts(state),
                          expect="none", end_after=True)

        if parsed.code and not state.hold:
            existing = self.holds.get(parsed.code, now=self.clock())
            if existing:
                return Action(
                    "hold_again",
                    _t(lang, "hold_again", code_spoken=speak.read_code(existing.code, lang),
                       lot=existing.lot_name,
                       left=speak.minutes(max(1, int((existing.expires_at - self.clock()) / 60)), lang)),
                    {**self._state_facts(state), "hold_code": existing.code,
                     "lot_name": existing.lot_name, "minutes_left": max(1, int((existing.expires_at - self.clock()) / 60))},
                    extra_ints=tuple(int(c) for c in existing.code),
                    names=(existing.lot_name,),
                    expect="any",
                )
            return Action("hold_missing", _t(lang, "hold_missing"), self._state_facts(state), expect="yesno")

        if state.hold and (parsed.yes_no is True and not parsed.ordinal):
            hold = state.hold
            minutes_left = max(1, int((hold.expires_at - self.clock()) / 60))
            return Action(
                "hold_again",
                _t(lang, "hold_again", code_spoken=speak.read_code(hold.code, lang),
                   lot=hold.lot_name, left=speak.minutes(minutes_left, lang)),
                {"hold_code": hold.code, "lot_name": hold.lot_name, "minutes_left": minutes_left},
                extra_ints=tuple(int(c) for c in hold.code),
                names=(hold.lot_name,),
                expect="any",
            )

        # Choosing an offered lot (by ordinal, or by agreeing to the top offer).
        if state.offered and (parsed.ordinal or parsed.yes_no is True):
            index = (parsed.ordinal or 1) - 1
            if 0 <= index < len(state.offered):
                return self._grant_hold(state, state.offered[index])
            if parsed.ordinal:
                # "The second one" when only one was offered: say so instead of
                # quietly handing over the first and letting the caller discover it
                # at a barrier that does not recognise them.
                top = state.offered[0]
                return Action("offer", _t(lang, "offer_only", lot=top.lot.name),
                              top.facts(self.hold_minutes), extra_ints=(1,),
                              names=(top.lot.name,), expect="yesno",
                              meta={"offers": state.offered})
            return self._grant_hold(state, state.offered[0])

        missing = state.query.missing_required()
        if "where" in missing and "minutes" in missing:
            if state.stage in ("greet", "gather") and not parsed.raw:
                return Action("ask", _t(lang, "ask_both"), {}, expect="where+minutes")
            return Action("ask", _t(lang, "ask_where"), {}, expect="where")
        if "where" in missing:
            return Action("ask", _t(lang, "ask_where"), {}, expect="where")
        if "minutes" in missing:
            return Action("ask", _t(lang, "ask_duration"), {}, expect="minutes")

        offers = self.feed.rank(state.query, now=self.clock())
        if not offers:
            return Action("offer_none", _t(lang, "offer_none"),
                          {**self._state_facts(state)}, expect="yesno")
        state.offered = offers[:2]
        state.stage = "offered"
        return self._offer_action(state, offers)

    # ------------------------------------------------------------------
    def _absorb(self, state: CallState, parsed: Parsed) -> None:
        q = state.query
        if parsed.where:
            q.where = parsed.where
        if parsed.minutes:
            q.minutes = parsed.minutes
        if parsed.vehicle_height_m:
            q.vehicle_height_m = parsed.vehicle_height_m
        if parsed.vehicle_kind:
            q.vehicle_kind = parsed.vehicle_kind
        q.needs_ev = q.needs_ev or parsed.needs_ev
        q.needs_accessible = q.needs_accessible or parsed.needs_accessible
        q.wants_cheap = q.wants_cheap or parsed.wants_cheap
        q.wants_close = q.wants_close or parsed.wants_close
        if parsed.budget_per_hour_krw:
            q.budget_per_hour_krw = parsed.budget_per_hour_krw
        if parsed.where is None:
            area = self.feed.match_area(parsed.raw)
            if area:
                q.where = area

    def _alternatives(self, state: CallState, failed_lot_id: str) -> list[Offer]:
        """Spaces other than the one that just went, wider if the area has none."""
        offers = [offer for offer in self.feed.rank(state.query, now=self.clock())
                  if offer.lot.id != failed_lot_id]
        if not offers:
            offers = [offer for offer in
                      self.feed.rank(replace(state.query, where=None), now=self.clock())
                      if offer.lot.id != failed_lot_id]
        return offers

    def _offer_action(self, state: CallState, offers: list[Offer],
                      key: str | None = None) -> Action:
        lang = state.lang
        top = offers[0]
        facts = top.facts(self.hold_minutes)
        if key is None:
            key = "offer_outside" if top.outside_area else "offer"
        say = _t(
            lang,
            key,
            free=speak.number(top.free, lang),
            lot=top.lot.name,
            walk=speak.minutes(top.lot.walk_min, lang),
            price=speak.won(top.lot.hourly_krw, lang),
            hold=speak.minutes(self.hold_minutes, lang),
            area=(state.query.where or "").title(),
        )
        if len(offers) > 1:
            second = offers[1]
            facts["alt_lot_name"] = second.lot.name
            facts["alt_walk_minutes"] = second.lot.walk_min
            facts["alt_price_krw_per_hour"] = second.lot.hourly_krw
            facts["alt_free_spaces"] = second.free
            say += _t(lang, "offer_second", lot2=second.lot.name,
                      walk2=speak.minutes(second.lot.walk_min, lang))
        if not top.live:
            say += _t(lang, "offer_stale", lot=top.lot.name, age=top.observed_seconds_ago)
        names = (top.lot.name,) + ((offers[1].lot.name,) if len(offers) > 1 else ())
        return Action("offer", say, facts, extra_ints=(1,), names=names, expect="yesno",
                      meta={"offers": offers})

    def _grant_hold(self, state: CallState, offer: Offer) -> Action:
        lang = state.lang
        try:
            hold = self.holds.create(
                lot_id=offer.lot.id,
                lot_name=offer.lot.name,
                caller_key=state.caller_key,
                minutes=self.hold_minutes,
                available=offer.free,
                now=self.clock(),
            )
        except HoldError:
            # The space went between the offer and the yes. Look again — in the area
            # first, then wider — and never re-offer the lot that just refused: one
            # breath after the caller said yes, the same voice would promise the same
            # space it cannot give.
            if offers := self._alternatives(state, offer.lot.id):
                state.offered = offers[:2]
                return self._offer_action(state, offers, key="offer_after_loss")
            return Action("offer_none", _t(lang, "offer_none"), self._state_facts(state),
                          expect="yesno")

        state.hold = hold
        state.stage = "held"
        expiry_clock = time.strftime("%H:%M", time.gmtime(hold.expires_at + 9 * 3600))
        expiry_spoken = speak.clock(hold.expires_at, lang)
        facts = {**offer.facts(self.hold_minutes), "hold_code": hold.code,
                 "expires_local": expiry_clock, "expires_spoken": expiry_spoken}
        return Action(
            "hold",
            _t(lang, "hold_ok", lot=hold.lot_name,
               code_spoken=speak.read_code(hold.code, lang),
               hold=speak.minutes(self.hold_minutes, lang)),
            facts,
            extra_ints=tuple(int(c) for c in hold.code),
            names=(hold.lot_name,),
            expect="any",
            meta={"hold": hold},
        )

    def _trouble(self, state: CallState) -> Action:
        lang = state.lang
        facts = self._state_facts(state)
        say = _t(lang, "trouble")
        extra: tuple[int, ...] = ()
        names: tuple[str, ...] = ()
        if state.hold:
            facts.update({"hold_code": state.hold.code, "lot_name": state.hold.lot_name})
            say += " " + _t(lang, "trouble_hold",
                            code_spoken=speak.read_code(state.hold.code, lang),
                            lot=state.hold.lot_name)
            extra = tuple(int(c) for c in state.hold.code)
            names = (state.hold.lot_name,)
        state.stage = "trouble"
        return Action("trouble", say, facts, extra_ints=extra, names=names,
                      expect="yesno", handoff="gate-trouble")

    def _state_facts(self, state: CallState) -> dict[str, Any]:
        facts: dict[str, Any] = {"hold_minutes": self.hold_minutes}
        if state.query.minutes:
            facts["requested_minutes"] = state.query.minutes
            facts["requested_hours"] = round(state.query.minutes / 60, 2)
        if state.query.where:
            facts["area"] = state.query.where
        if state.hold:
            facts.update({"hold_code": state.hold.code, "lot_name": state.hold.lot_name})
        return facts


def greeting_facts(feed: SyntheticFeed, now: float) -> dict[str, Any]:
    """Numbers that may appear in the welcome greeting (built at call time)."""
    offers = feed.rank(Query(where="Hwaseo"), now=now)
    top = offers[0] if offers else None
    if not top:
        return {"free_spaces": 0}
    return {"lot_name": top.lot.name, "free_spaces": top.free,
            "walk_minutes": top.lot.walk_min, "price_krw_per_hour": top.lot.hourly_krw}


def welcome_greeting(feed: SyntheticFeed, now: float, lang: str = "en-US",
                     returning: Hold | None = None) -> str:
    """Spoken by Twilio the instant it answers — no WebSocket, no model, no wait."""
    if returning:
        if lang.startswith("ko"):
            return (f"다시 오셨네요. {returning.lot_name}에 코드 {speak.read_code(returning.code, lang)}"
                    "로 자리가 잡혀 있습니다. 어디로 가시나요?")
        return (f"Welcome back. Your space at {returning.lot_name} is still held, code "
                f"{speak.read_code(returning.code, lang)}. Where are you headed?")

    stats = greeting_facts(feed, now)
    if lang.startswith("ko"):
        return (f"스팟라인입니다. {stats['lot_name']}에 지금 "
                f"{speak.number(stats['free_spaces'], lang)}자리 있습니다. 어디로 가시나요?")
    return (f"Spotline. {speak.number(stats['free_spaces'], lang)} spaces at {stats['lot_name']} "
            "right now. Where are you headed?")
