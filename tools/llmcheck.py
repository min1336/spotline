"""Is the model actually reachable? One round trip, the exact error, no guessing.

    python -m tools.llmcheck

The agent is built to survive a dead model (it falls back to templates), which
means a misconfigured key can look like "the agent is a bit plain" instead of an
error. Run this after you set LLM_PROVIDER / LLM_MODEL / the key.
"""

from __future__ import annotations

import asyncio
import time

import httpx

from spotline.brain import Brain, BrainConfig
from spotline.core.models import CallState
from spotline.core import guard, speak
from spotline.core.policy import Action


async def main() -> int:
    cfg = BrainConfig.from_env()
    print(f"provider      : {cfg.provider}")
    print(f"model         : {cfg.model or '(none)'}")
    print(f"key present   : {bool(cfg.api_key)}")
    print(f"extract budget: {cfg.extract_timeout_ms} ms")
    print(f"phrase budget : {cfg.phrase_timeout_ms} ms")
    if cfg.provider == "none":
        print("\nLLM_PROVIDER is 'none': the agent will speak the deterministic templates only.")
        return 0

    brain = Brain(cfg)
    state = CallState(call_sid="check", session_id="check", caller_key="check")
    state.remember("caller", "I'm near Hwaseo station for two hours")

    started = time.perf_counter()
    try:
        extra = await brain.understand("I'm near Hwaseo station for two hours, with a roof box", state)
    except Exception as exc:  # noqa: BLE001
        print(f"\nFAIL understand: {type(exc).__name__}: {exc}")
        return 1
    took = (time.perf_counter() - started) * 1000
    print(f"\nunderstand    : {took:.0f} ms -> {extra}")
    if extra is None:
        print("FAIL: no JSON came back. Check the key, the model name and the balance.")
        await _explain(cfg)
        return 1

    action = Action(
        kind="offer",
        say="Four spaces at Hwaseo Station West right now - three minutes on foot, "
            "one thousand five hundred won an hour.",
        facts={"free_spaces": 4, "walk_minutes": 3, "price_krw_per_hour": 1500,
               "lot_name": "Hwaseo Station West", "hold_minutes": 10},
        names=("Hwaseo Station West",),
    )
    started = time.perf_counter()
    try:
        draft = await brain.phrase(action, state)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL phrase: {type(exc).__name__}: {exc}")
        return 1
    took = (time.perf_counter() - started) * 1000
    print(f"phrase        : {took:.0f} ms -> {draft!r}")
    if not draft:
        print("FAIL: the model returned nothing for a phrasing request.")
        await _explain(cfg)
        return 1

    clean = speak.for_tts(draft, "en-US")
    verdict = guard.check(clean, action.facts, action.extra_ints, action.names)
    print(f"as spoken     : {clean}")
    print(f"fact guard    : {'pass' if verdict.ok else 'TRIPPED -> ' + verdict.reason}")
    if not verdict.ok:
        print("The caller would hear the template instead of this sentence.")
    return 0


async def _explain(cfg: BrainConfig) -> None:
    """Make the failure specific: HTTP status and body, not a stack trace."""
    if cfg.provider == "anthropic":
        url = "https://api.anthropic.com/v1/messages"
        headers = {"x-api-key": cfg.api_key, "anthropic-version": "2023-06-01"}
        body = {"model": cfg.model, "max_tokens": 8,
                "messages": [{"role": "user", "content": "hi"}]}
    elif cfg.provider == "openai":
        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Authorization": f"Bearer {cfg.api_key}"}
        body = {"model": cfg.model, "max_completion_tokens": 8,
                "messages": [{"role": "user", "content": "hi"}]}
    elif cfg.provider == "gemini":
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{cfg.model}:generateContent?key={cfg.api_key}")
        headers = {}
        body = {"contents": [{"parts": [{"text": "hi"}]}]}
    else:
        return
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(url, headers=headers, json=body)
        print(f"\n{cfg.provider} said: HTTP {response.status_code} {response.text[:300]}")
        if response.status_code == 400 and "credit" in response.text.lower():
            print("That is a billing problem, not a code problem.")
        if response.status_code == 404:
            print("Model name is wrong for this account. Copy the exact id from the provider console.")
    except httpx.HTTPError as exc:
        print(f"\ncould not reach the provider: {exc}")


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
