"""One phone call, from setup message to hang-up.

The session owns the things that decide whether a caller stays on the line:
turn-taking, barge-in, silence, the hard deadlines, and the guarantee that every
sentence spoken has passed the fact guard.

Deliberate trade-off: replies are generated completely before the first word is
spoken. Streaming the first sentence would save ~400 ms, but leaves a talk cycle
that may never receive its final token when the model stalls. On a phone line that
is a caller talking over an agent that does not know it finished. The reply budget
is 2.5 s, the template is already in hand, and the measured p95 is on /metrics.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Callable

import httpx

from .brain import Brain, merge_parsed
from .config import Settings
from .core import guard, speak
from .core.models import CallState
from .core.nlu import Parsed, normalise_lang, parse
from .core.policy import Action, Policy
from .metrics import Metrics
from .relay import RelayWriter

SAFE_LINE = {
    "en-US": "Sorry — I lost the details there. Give me the area and the hours again?",
    "ko-KR": "죄송합니다. 다시 한 번 어느 쪽인지, 몇 시간인지 말씀해 주시겠어요?",
}
NUDGE = {"en-US": "Are you still there?", "ko-KR": "계속 듣고 있습니다."}
BYE = {"en-US": "I'll let you go. Safe drive.", "ko-KR": "그럼 끊겠습니다. 안전운전하세요."}


class Aborted(Exception):
    """The caller started talking, or the call ended, while we were mid-sentence."""


@dataclass
class Deps:
    settings: Settings
    policy: Policy
    brain: Brain
    metrics: Metrics
    clock: Callable[[], float] = time.time
    persist: Callable[[str, dict], None] | None = None


class CallSession:
    def __init__(self, writer: RelayWriter, deps: Deps, *, session_id: str = "",
                 call_sid: str = "", caller_key: str = "", lang: str | None = None,
                 restored: dict | None = None) -> None:
        self.writer = writer
        self.deps = deps
        self.state = CallState(call_sid=call_sid, session_id=session_id, caller_key=caller_key)
        self.state.lang = lang or deps.settings.default_lang
        self.generation = 0
        self.closed = False
        self.started_at = deps.clock()
        self._silence: asyncio.Task | None = None
        self._turn: asyncio.Task | None = None
        self.last_source = "template"
        self._guard_tripped = False
        if restored:
            self._load(restored)

    # ------------------------------------------------------------------ wire
    async def feed(self, raw: str | dict) -> None:
        try:
            message = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError:
            self.deps.metrics.record("error", code="bad_json")
            return
        kind = message.get("type")
        if kind == "setup":
            await self._on_setup(message)
        elif kind == "prompt":
            await self._on_prompt(message)
        elif kind == "interrupt":
            await self._on_interrupt(message)
        elif kind == "dtmf":
            await self._on_dtmf(message)
        elif kind == "error":
            await self._on_error(message)
        else:
            # tokens-played, speaker-events, info: logged, never fatal.
            self.deps.metrics.record("event", kind=str(kind))

    async def close(self) -> None:
        self.closed = True
        self._cancel_silence()
        if self._turn and not self._turn.done():
            self._turn.cancel()

    # ----------------------------------------------------------------- slots
    async def _on_setup(self, message: dict) -> None:
        self.state.session_id = message.get("sessionId") or self.state.session_id
        self.state.call_sid = message.get("callSid") or self.state.call_sid
        custom = message.get("customParameters") or {}
        if normalise_lang(custom.get("lang")):
            self.state.lang = normalise_lang(custom.get("lang"))
        if message.get("connectionType") == "reconnect":
            self.deps.metrics.record("reconnect", attempt=message.get("reconnectAttempt"))
            return
        self.deps.metrics.record("call_start", direction=message.get("direction"))

    async def _on_prompt(self, message: dict) -> None:
        if self.closed:
            return
        if message.get("last") is False:
            return  # partial transcript: never act on half a sentence
        text = message.get("voicePrompt") or ""
        lang = normalise_lang(message.get("lang"))
        if lang:
            self.state.lang = lang
        self._cancel_silence()
        self.generation += 1
        gen = self.generation
        if self._turn and not self._turn.done():
            self._turn.cancel()
        self._turn = asyncio.create_task(self._turn_task(text, gen))

    async def _on_interrupt(self, message: dict) -> None:
        self.generation += 1  # anything still queued is now stale
        self.deps.metrics.record("interrupt",
                                 ms=message.get("durationUntilInterruptMs"),
                                 heard=(message.get("utteranceUntilInterrupt") or "")[:60])
        self._cancel_silence()

    async def _on_dtmf(self, message: dict) -> None:
        digit = str(message.get("digit") or "")
        if not digit:
            return
        self.deps.metrics.record("dtmf", digit=digit)
        if self.state.offered and digit in ("1", "2"):
            self._cancel_silence()
            self.generation += 1
            gen = self.generation
            parsed = Parsed(raw=digit, ordinal=int(digit), yes_no=True)
            action = self.deps.policy.respond(self.state, parsed)
            await self._deliver(action, gen, time.perf_counter())

    async def _on_error(self, message: dict) -> None:
        self.deps.metrics.record("error", code=str(message.get("code") or "?"),
                                 description=(message.get("description") or "")[:160])

    # ------------------------------------------------------------------ turn
    async def _turn_task(self, text: str, gen: int) -> None:
        started = time.perf_counter()
        try:
            if self.deps.clock() - self.started_at > self.deps.settings.max_call_s:
                # Transcripts are 15 minutes by default: a call that never ends is a
                # bill and a stuck line. Say goodbye like a person would.
                self.deps.metrics.record("max_duration")
                await self._speak_text(BYE.get(self.state.lang, BYE["en-US"]), gen)
                await self._safe_write(lambda: self.writer.hang_up(
                    {"reasonCode": "max-duration", "lang": self.state.lang}))
                self.closed = True
                return
            parsed = parse(text)
            if parsed.lang:
                self.state.lang = parsed.lang  # hangul on the wire beats the STT guess
            extra = None
            if self.deps.brain.enabled:
                try:
                    extra = await self.deps.brain.understand(text, self.state)
                except Exception:  # noqa: BLE001 - a provider outage is not a call failure
                    self.deps.metrics.record("llm_understand_failed")
                    extra = None
            parsed = merge_parsed(parsed, extra)
            if self.closed or gen != self.generation:
                return
            action = self.deps.policy.respond(self.state, parsed)
            self.state.remember("caller", text)
            if action.kind != "hold":
                self.state.stage = "offered" if action.kind == "offer" else self.state.stage
            await self._deliver(action, gen, started)
        except Aborted:
            return
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a live call must survive any bug
            self.deps.metrics.record("error", code=type(exc).__name__,
                                     detail=str(exc)[:120])
            await self._speak_text(SAFE_LINE.get(self.state.lang, SAFE_LINE["en-US"]), gen)

    async def _deliver(self, action: Action, gen: int, started: float) -> None:
        await self._speak_action(action, gen, started)
        if action.kind == "hold":
            self.deps.metrics.record("hold")
        if action.kind == "transfer":
            handoff = {
                "reasonCode": action.handoff or "live-agent-handoff",
                "hold_code": (self.state.hold.code if self.state.hold else ""),
                "lot_name": self.state.hold.lot_name if self.state.hold else "",
                "issue": action.meta.get("issue", "gate"),
                "lang": self.state.lang,
            }
            await self._safe_write(lambda: self.writer.hang_up(handoff))
            self.closed = True
            self.deps.metrics.record("transfer", reason=handoff["reasonCode"])
            return
        self.state.remember("agent", action.say)
        self._persist()
        if action.end_after:
            await self._safe_write(lambda: self.writer.hang_up(
                {"reasonCode": "caller-done", "lang": self.state.lang}))
            self.closed = True
            return
        self._arm_silence()

    # ---------------------------------------------------------------- speech
    async def _speak_action(self, action: Action, gen: int, started: float) -> None:
        lang = self.state.lang
        text, source = None, "template"
        self._guard_tripped = False
        if self.deps.brain.enabled:
            try:
                draft = await asyncio.wait_for(
                    self.deps.brain.phrase(action, self.state),
                    timeout=self.deps.settings.llm_phrase_s,
                )
            except (asyncio.TimeoutError, httpx.HTTPError, RuntimeError, ValueError):
                draft = None
            if draft and draft.strip():
                clean = speak.for_tts(draft, lang)
                verdict = guard.check(clean, action.facts, action.extra_ints, action.names)
                if clean and verdict.ok:
                    text, source = clean, "llm"
                else:
                    self._guard_tripped = True
                    self.deps.metrics.record("guard_trip", reason=verdict.reason,
                                             kind=action.kind)
        if text is None:
            text = speak.for_tts(action.say, lang)
            verdict = guard.check(text, action.facts, action.extra_ints, action.names)
            if not verdict.ok:
                # A template failing its own guard is a code bug; never speak it.
                self.deps.metrics.record("error", code="template_guard",
                                         reason=verdict.reason)
                text = SAFE_LINE.get(lang, SAFE_LINE["en-US"])
        await self._emit_all(text, gen, started, source)

    async def _speak_text(self, text: str, gen: int) -> None:
        await self._emit_all(speak.for_tts(text, self.state.lang), gen,
                             time.perf_counter(), "template")

    async def _emit_all(self, text: str, gen: int, started: float, source: str) -> None:
        chunks = speak.split_for_streaming(text)
        if not chunks:
            return
        for index, chunk in enumerate(chunks):
            last = index == len(chunks) - 1
            await self._emit(chunk, gen, last)
            if index == 0:
                latency_ms = (time.perf_counter() - started) * 1000
                self.deps.metrics.record("turn", latency_ms, source=source, chars=len(text),
                                         guard_tripped=self._guard_tripped)
        self.last_source = source

    async def _emit(self, chunk: str, gen: int, last: bool) -> None:
        if self.closed or gen != self.generation:
            raise Aborted()
        await self._safe_write(lambda: self.writer.say(chunk, last=last, lang=self.state.lang))

    async def _safe_write(self, call) -> None:
        try:
            await call()
        except (ConnectionError, RuntimeError) as exc:
            self.deps.metrics.record("error", code="ws_write", detail=str(exc)[:80])
            self.closed = True
            raise Aborted() from exc

    # ---------------------------------------------------------------- silence
    def _arm_silence(self) -> None:
        self._cancel_silence()
        if self.closed:
            return
        self._silence = asyncio.create_task(self._silence_loop())

    def _cancel_silence(self) -> None:
        if self._silence and not self._silence.done():
            self._silence.cancel()
        self._silence = None

    async def _silence_loop(self) -> None:
        settings = self.deps.settings
        gen = self.generation
        try:
            await asyncio.sleep(settings.silence_nudge_s)
            if self.closed or gen != self.generation:
                return
            self.deps.metrics.record("silence_nudge")
            await self._emit_all(speak.for_tts(NUDGE.get(self.state.lang, NUDGE["en-US"])),
                                 gen, time.perf_counter(), "template")
            await asyncio.sleep(settings.silence_hangup_s)
            if self.closed or gen != self.generation:
                return
            self.deps.metrics.record("silence_hangup")
            await self._emit_all(speak.for_tts(BYE.get(self.state.lang, BYE["en-US"])),
                                 gen, time.perf_counter(), "template")
            await self._safe_write(lambda: self.writer.hang_up(
                {"reasonCode": "silence", "lang": self.state.lang}))
            self.closed = True
        except (asyncio.CancelledError, Aborted):
            return

    # ------------------------------------------------------------- persistence
    def _snapshot(self) -> dict:
        return {
            "lang": self.state.lang,
            "stage": self.state.stage,
            "query": self.state.query.__dict__,
            "turns": [t.__dict__ for t in self.state.turns[-6:]],
            "hold_code": self.state.hold.code if self.state.hold else None,
            "offered": [o.lot.id for o in self.state.offered],
        }

    def _load(self, data: dict) -> None:
        self.state.lang = data.get("lang", self.state.lang)
        self.state.stage = data.get("stage", "gather")
        for key, value in (data.get("query") or {}).items():
            if hasattr(self.state.query, key):
                setattr(self.state.query, key, value)
        from .core.models import Turn

        self.state.turns = [Turn(**t) for t in data.get("turns", [])]

    def _persist(self) -> None:
        if self.deps.persist and self.state.session_id:
            try:
                self.deps.persist(self.state.session_id, self._snapshot())
            except Exception:  # noqa: BLE001 - persistence must never break a call
                self.deps.metrics.record("error", code="persist")
