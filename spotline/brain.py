"""The language model, deliberately on a leash.

Two calls per turn, both with a hard deadline and both skippable:

* ``understand``  — turns messy speech into slots. Loses to nobody if it fails:
  ``nlu.parse`` already ran and its answers win on anything unambiguous.
* ``phrase``      — re-says a sentence the policy already decided. It never sees
  a chance to change facts, because the fact guard re-checks every sentence
  before Twilio is allowed to speak it.

Providers: Anthropic, OpenAI, Gemini, or ``none`` (templates only). Plain HTTP, no
SDK, so the container stays small and starts in a second.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass

import httpx

from .core.models import CallState
from .core.nlu import Parsed, parse
from .core.policy import Action

EXTRACT_SCHEMA_HINT = """Return ONE json object, no prose, with exactly these keys:
{"where": string|null,            // area name the caller gave, in English if possible
 "minutes": integer|null,         // parking duration in minutes
 "vehicle_kind": "sedan"|"suv"|"suv_roofbox"|"van"|"truck"|null,
 "vehicle_height_m": number|null,
 "needs_ev": boolean|null,
 "needs_accessible": boolean|null,
 "wants_cheap": boolean|null,
 "wants_close": boolean|null,
 "confirm": boolean|null,         // agreeing to the offer just made
 "choose": 1|2|null,              // which offered lot the caller picked
 "human": boolean|null,           // asks for a person
 "gate_issue": boolean|null,      // barrier will not open
 "cancel": boolean|null,
 "lang": "en-US"|"ko-KR"}
Use null for anything the caller did not say. Never guess a duration or a place."""


@dataclass
class BrainConfig:
    provider: str = "none"          # none | anthropic | openai | gemini
    model: str = ""
    api_key: str = ""
    extract_timeout_ms: int = 900
    phrase_timeout_ms: int = 2500
    max_tokens: int = 160

    @classmethod
    def from_env(cls) -> "BrainConfig":
        provider = (os.getenv("LLM_PROVIDER") or "").strip().lower()
        if not provider:
            provider = "anthropic" if os.getenv("ANTHROPIC_API_KEY") else "none"
        default_models = {
            "anthropic": "claude-haiku-4-5-20251001",
            "openai": "gpt-4.1-mini",
            "gemini": "gemini-2.5-flash",
        }
        key_env = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY",
                   "gemini": "GEMINI_API_KEY"}.get(provider, "")
        return cls(
            provider=provider,
            model=os.getenv("LLM_MODEL") or default_models.get(provider, ""),
            api_key=os.getenv(key_env, "") if key_env else "",
            extract_timeout_ms=int(os.getenv("LLM_EXTRACT_TIMEOUT_MS", "900")),
            phrase_timeout_ms=int(os.getenv("LLM_PHRASE_TIMEOUT_MS", "2500")),
        )


class Brain:
    def __init__(self, cfg: BrainConfig | None = None) -> None:
        self.cfg = cfg or BrainConfig.from_env()
        self.enabled = self.cfg.provider != "none" and bool(self.cfg.api_key)

    # ------------------------------------------------------------------ text
    def _system_phrase(self, lang: str) -> str:
        return (
            "You are the voice of Spotline, the phone line of a parking operator in Suwon, Korea.\n"
            "You are speaking out loud on a phone call to someone who is driving.\n"
            "Rules that are never broken:\n"
            "1. Say only what the PLAN means. You may make it sound human, never different.\n"
            "2. Use only the numbers in FACTS. Do not add, round or compute a new number.\n"
            "3. Two sentences maximum, under thirty words. No lists, no markdown, no emoji.\n"
            f"4. Answer in {'Korean' if lang.startswith('ko') else 'English'}.\n"
            "5. Never ask more than one question."
        )

    async def understand(self, text: str, state: CallState) -> dict | None:
        if not self.enabled or not text.strip():
            return None
        prompt = (
            f"Caller said: {text!r}\n"
            f"Known so far: where={state.query.where!r}, minutes={state.query.minutes!r}, "
            f"offered={[o.lot.name for o in state.offered]}, "
            f"has_hold={bool(state.hold)}\n"
            f"Stage: {state.stage}\n\n{EXTRACT_SCHEMA_HINT}"
        )
        try:
            raw = await asyncio.wait_for(
                self._complete(prompt, system="You extract fields from phone transcripts. "
                                             "You answer with one json object and nothing else.",
                               max_tokens=220),
                timeout=self.cfg.extract_timeout_ms / 1000,
            )
        except (asyncio.TimeoutError, httpx.HTTPError, RuntimeError, KeyError):
            return None
        return _first_json(raw)

    async def phrase(self, action: Action, state: CallState) -> str | None:
        if not self.enabled:
            return None
        facts = json.dumps(action.facts, ensure_ascii=False, default=str)
        prompt = (
            f"FACTS: {facts}\n"
            f"PLAN: {action.say}\n"
            f"Recent turns:\n{state.transcript() or '(call just started)'}\n"
            "Say the plan now, naturally, in your own words."
        )
        try:
            return await asyncio.wait_for(
                self._complete(prompt, system=self._system_phrase(state.lang),
                               max_tokens=self.cfg.max_tokens),
                timeout=self.cfg.phrase_timeout_ms / 1000,
            )
        except (asyncio.TimeoutError, httpx.HTTPError, RuntimeError, KeyError):
            return None

    # -------------------------------------------------------------- provider
    async def _complete(self, prompt: str, system: str, max_tokens: int) -> str:
        async with httpx.AsyncClient(timeout=self.cfg.phrase_timeout_ms / 1000) as client:
            provider = self.cfg.provider
            if provider == "anthropic":
                resp = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={"x-api-key": self.cfg.api_key, "anthropic-version": "2023-06-01"},
                    json={"model": self.cfg.model, "max_tokens": max_tokens,
                          "system": system, "temperature": 0.2,
                          "messages": [{"role": "user", "content": prompt}]},
                )
                resp.raise_for_status()
                data = resp.json()
                return "".join(block.get("text", "") for block in data.get("content", []))
            if provider == "openai":
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {self.cfg.api_key}"},
                    json={"model": self.cfg.model, "max_completion_tokens": max_tokens,
                          "messages": [{"role": "system", "content": system},
                                       {"role": "user", "content": prompt}]},
                )
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"]
            if provider == "gemini":
                url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
                       f"{self.cfg.model}:generateContent?key={self.cfg.api_key}")
                resp = await client.post(url, json={
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"maxOutputTokens": max_tokens}})
                resp.raise_for_status()
                return resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        raise RuntimeError(f"unknown provider {self.cfg.provider}")

def _first_json(text: str) -> dict | None:
    if not text:
        return None
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    value = json.loads(text[start : i + 1])
                except json.JSONDecodeError:
                    start = -1
                    continue
                return value if isinstance(value, dict) else None
    return None


def merge_parsed(base: Parsed, extra: dict | None) -> Parsed:
    """Deterministic parse wins on anything unambiguous; the model fills the rest."""
    if not extra:
        return base
    merged = Parsed(**{**base.__dict__})
    if not merged.where and isinstance(extra.get("where"), str):
        merged.where = extra["where"].strip() or None
    if merged.minutes is None and isinstance(extra.get("minutes"), (int, float)):
        value = int(extra["minutes"])
        if 5 <= value <= 24 * 60:
            merged.minutes = value
    if not merged.vehicle_kind and isinstance(extra.get("vehicle_kind"), str):
        if extra["vehicle_kind"] in ("sedan", "suv", "suv_roofbox", "van", "truck"):
            merged.vehicle_kind = extra["vehicle_kind"]
    if merged.vehicle_height_m is None and isinstance(extra.get("vehicle_height_m"), (int, float)):
        merged.vehicle_height_m = float(extra["vehicle_height_m"])
    for flag in ("needs_ev", "needs_accessible", "wants_cheap", "wants_close",
                 "human", "gate_issue", "cancel"):
        if not getattr(merged, flag) and extra.get(flag) is True:
            setattr(merged, flag, True)
    if merged.yes_no is None and isinstance(extra.get("confirm"), bool):
        merged.yes_no = extra["confirm"]
    if merged.ordinal is None and extra.get("choose") in (1, 2):
        merged.ordinal = int(extra["choose"])
    if isinstance(extra.get("lang"), str) and extra["lang"] in ("en-US", "ko-KR"):
        merged.lang = extra["lang"]
    return merged


def parse_and_merge(text: str, extra: dict | None) -> Parsed:
    return merge_parsed(parse(text), extra)


class FakeBrain(Brain):
    """Scripted model for tests and for the simulator's hermetic runs."""

    def __init__(self, extra: dict | None = None, reply: str | None = None,
                 enabled: bool = True) -> None:
        super().__init__(BrainConfig(provider="none"))
        self.extra = extra or {}
        self.reply = reply
        self.enabled = enabled
        self.phrase_calls = 0

    async def understand(self, text: str, state: CallState) -> dict | None:
        return self.extra

    async def phrase(self, action: Action, state: CallState) -> str | None:
        self.phrase_calls += 1
        return self.reply
