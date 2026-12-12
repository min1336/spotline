"""Pre-flight: prove the whole chain works before anyone buys a number.

This tool is the answer to "you cannot have tested it, you never called it". It
starts the real ASGI server on a real socket, fetches the real TwiML, then drives
a full conversation over a real WebSocket while speaking the exact Conversation
Relay protocol. Every message the server sends is validated against Twilio's
documented schema; every reply has to arrive inside the latency budget; the gate
code in the transcript has to exist in the store.

    python -m tools.preflight          # prints a report, exit code 1 on failure
"""

from __future__ import annotations

import argparse
import json
import socket
import threading
import time

import httpx
import uvicorn

from spotline import relay, twiml
from spotline.config import Settings
from spotline.main import create_app
from spotline.sim import SimulatedCall

CALLS = {
    "english_hold": {
        "lang": "en-US",
        "turns": ["I'm near Hwaseo station for about two hours, SUV with a roof box",
                  "yes please"],
    },
    "korean_hold": {
        "lang": "ko-KR",
        "turns": ["화서역 근처에 두 시간 주차할 건데요", "네"],
    },
    "gate_then_human": {
        "lang": "en-US",
        "turns": ["near Paldalmun for one hour", "yes", "the barrier will not open", "yes"],
    },
}


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def run_preflight(*, verbose: bool = True, budget_ms: float = 3000.0) -> dict:
    port = _free_port()
    settings = Settings(public_base_url=f"http://127.0.0.1:{port}", demo_mode=True,
                        signature_mode="off", db_path=":memory:")
    app = create_app(settings)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # not in the main thread
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    report: dict = {"port": port, "checks": [], "calls": [], "ok": True}

    def check(name: str, ok: bool, detail: str = "") -> None:
        report["checks"].append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            report["ok"] = False

    def say(line: str) -> None:
        if verbose:
            print(line)

    base = f"http://127.0.0.1:{port}"
    try:
        _wait_for(base, timeout=15)
        healthy = httpx.get(base + "/healthz", timeout=5).json()
        check("healthz responds", True, f"version {healthy.get('version')}")
        check("twiml lints clean", healthy.get("twiml_lint") == [], str(healthy.get("twiml_lint")))

        voice = httpx.post(base + "/voice", data={"From": "+15550100222", "CallSid": "CA-PRE"},
                           timeout=5)
        check("inbound TwiML 200", voice.status_code == 200, voice.headers.get("content-type", ""))
        check("inbound TwiML lints clean", twiml.lint_twiml(voice.text) == [])
        check("welcome greeting is spoken, not blank",
              "welcomeGreeting=" in voice.text and "spaces at" in voice.text)

        ws_url = f"ws://127.0.0.1:{port}/ws"
        store = app.state.store
        for name, script in CALLS.items():
            before = {h["code"] for h in store.active_holds()}
            result = _run_call(ws_url, script, budget_ms)
            after = {h["code"] for h in store.active_holds()}
            result["hold_codes"] = sorted(after - before)
            result["name"] = name
            report["calls"].append(result)
            check(f"{name}: completed", result["messages"] > 0, f"{result['messages']} messages")
            check(f"{name}: under {budget_ms:.0f} ms", result["worst_ms"] <= budget_ms,
                  f"worst {result['worst_ms']:.0f} ms")
            check(f"{name}: no relay errors", not result["violations"],
                  "; ".join(result["violations"][:2]))
            check(f"{name}: ended a talk cycle", result["closed_cycles"] >= len(script["turns"]),
                  f"{result['closed_cycles']} cycles")
            created = result["hold_codes"]
            if name == "gate_then_human":
                check(f"{name}: a hold was created", len(created) == 1, str(created))
            else:
                check(f"{name}: exactly one hold created", len(created) == 1, str(created))
                spoken = " ".join(reply for _, reply in result["transcript"])
                from spotline.core import speak

                if created:
                    check(f"{name}: the spoken code is a real hold",
                          speak.read_code(created[0], script["lang"]) in spoken,
                          speak.read_code(created[0], script["lang"]))
            if name == "gate_then_human":
                check(f"{name}: handed off with handoffData", result["handoff"] is not None,
                      json.dumps(result["handoff"], ensure_ascii=False))
    finally:
        server.should_exit = True
        thread.join(timeout=10)

    if verbose:
        _print_report(report)
    return report


def _run_call(ws_url: str, script: dict, budget_ms: float) -> dict:
    import asyncio

    return asyncio.run(_run_call_async(ws_url, script, budget_ms))


async def _run_call_async(ws_url: str, script: dict, budget_ms: float) -> dict:
    latencies: list[float] = []
    violations: list[str] = []
    hold_code = ""
    handoff = None
    closed_cycles = 0
    messages = 0
    async with SimulatedCall(ws_url, lang=script["lang"]) as call:
        for turn in script["turns"]:
            reply = await call.say(turn)
            latencies.append(reply.latency_ms)
            messages += len(reply.messages)
            for message in reply.messages:
                try:
                    relay.validate(message)
                except relay.ProtocolError as exc:
                    violations.append(str(exc))
            if any(m.get("type") == "error" for m in reply.messages):
                violations.append("relay error message")
            if reply.handoff:
                handoff = reply.handoff
            if reply.messages and reply.messages[-1].get("last") or reply.handoff:
                closed_cycles += 1
            for word in reply.text.split():
                digits = "".join(ch for ch in word if ch.isdigit())
                if len(digits) == 4:
                    hold_code = digits
    return {
        "messages": messages,
        "worst_ms": max(latencies) if latencies else 0.0,
        "mean_ms": sum(latencies) / len(latencies) if latencies else 0.0,
        "violations": violations,
        "hold_code": hold_code,
        "handoff": handoff,
        "closed_cycles": closed_cycles,
        "transcript": [(text, reply.text) for text, reply in call.transcript],
    }


def _wait_for(base: str, timeout: float) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            httpx.get(base + "/healthz", timeout=1)
            return
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError("server did not start")


def _print_report(report: dict) -> None:
    print("\nSpotline pre-flight\n" + "=" * 60)
    for entry in report["checks"]:
        mark = "ok  " if entry["ok"] else "FAIL"
        print(f"  [{mark}] {entry['name']}  {entry['detail']}")
    print("-" * 60)
    for call in report["calls"]:
        print(f"  {call['name']}: {call['messages']} messages, worst {call['worst_ms']:.0f} ms")
        for caller, agent in call["transcript"]:
            print(f"     caller: {caller}")
            print(f"     agent : {agent}")
    print("=" * 60)
    print("RESULT:", "PASS" if report["ok"] else "FAIL")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="End-to-end pre-flight (no Twilio needed).")
    parser.add_argument("--budget-ms", type=float, default=3000.0)
    args = parser.parse_args(argv)
    report = run_preflight(budget_ms=args.budget_ms)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
