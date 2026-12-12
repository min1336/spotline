"""A caller you can type for.

``python -m spotline.sim`` opens a WebSocket to a running server and speaks the
exact Conversation Relay protocol: the same setup message, the same prompt
messages, the same ``last`` semantics. That means a developer can rehearse a call,
and CI can assert on one, without a Twilio number, a credit card or a phone.

    python -m spotline.sim --script calls/gate-jam.txt
    python -m spotline.sim            # then type, one caller turn per line
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid
from dataclasses import dataclass, field

import websockets


@dataclass
class Reply:
    text: str
    messages: list[dict] = field(default_factory=list)
    latency_ms: float = 0.0
    ended: bool = False
    handoff: dict | None = None


class SimulatedCall:
    def __init__(self, url: str, call_from: str = "+15550100222",
                 lang: str = "en-US", timeout: float = 15.0) -> None:
        self.url = url
        self.from_ = call_from
        self.lang = lang
        self.timeout = timeout
        self.ws = None
        self.session_id = "VX" + uuid.uuid4().hex[:30].upper()
        self.transcript: list[tuple[str, Reply]] = []
        self.violations: list[str] = []

    async def __aenter__(self) -> "SimulatedCall":
        self.ws = await websockets.connect(self.url, open_timeout=self.timeout)
        await self.ws.send(json.dumps({
            "type": "setup",
            "sessionId": self.session_id,
            "callSid": "CA" + uuid.uuid4().hex[:30].upper(),
            "from": self.from_,
            "to": "+12025550100",
            "direction": "inbound",
            "callType": "PSTN",
            "customParameters": {"lang": self.lang},
        }))
        return self

    async def __aexit__(self, *exc) -> None:
        if self.ws:
            await self.ws.close()

    async def say(self, text: str, lang: str | None = None) -> Reply:
        started = time.perf_counter()
        await self.ws.send(json.dumps({"type": "prompt", "voicePrompt": text,
                                       "lang": lang or self.lang, "last": True}))
        reply = await self._collect(started)
        self.transcript.append((text, reply))
        return reply

    async def dtmf(self, digit: str) -> Reply:
        started = time.perf_counter()
        await self.ws.send(json.dumps({"type": "dtmf", "digit": digit}))
        reply = await self._collect(started)
        self.transcript.append((f"[dtmf {digit}]", reply))
        return reply

    async def silence(self, seconds: float) -> Reply:
        """Wait without speaking, the way a distracted driver does."""
        started = time.perf_counter()
        return await self._collect(started, idle_timeout=seconds)

    async def _trailing_end(self) -> dict | None:
        """After the final token, Twilio may hand the call back with an `end`."""
        try:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=0.4)
        except (asyncio.TimeoutError, Exception):  # noqa: BLE001 - no end is normal
            return None
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return message if message.get("type") in ("end", "error") else None

    async def _collect(self, started: float, idle_timeout: float | None = None) -> Reply:
        parts: list[str] = []
        messages: list[dict] = []
        deadline = time.perf_counter() + (idle_timeout or self.timeout)
        try:
            while True:
                remaining = max(0.01, deadline - time.perf_counter())
                raw = await asyncio.wait_for(self.ws.recv(), timeout=remaining)
                message = json.loads(raw)
                messages.append(message)
                if message.get("type") == "text":
                    parts.append(message.get("token", ""))
                    if message.get("last"):
                        spoke_at = (time.perf_counter() - started) * 1000
                        trailing = await self._trailing_end()
                        if trailing is not None:
                            messages.append(trailing)
                            return Reply(" ".join(parts).strip(), messages, spoke_at, True,
                                         json.loads(trailing["handoffData"])
                                         if trailing.get("handoffData") else None)
                        return Reply(" ".join(parts).strip(), messages, spoke_at, False, None)
                elif message.get("type") == "error":
                    self.violations.append(f"relay error {message.get('code')}: "
                                           f"{message.get('description')}")
                elif message.get("type") == "end":
                    handoff = message.get("handoffData")
                    return Reply(" ".join(parts).strip(), messages,
                                 (time.perf_counter() - started) * 1000, True,
                                 json.loads(handoff) if handoff else None)

        except asyncio.TimeoutError:
            pass
        return Reply(" ".join(parts).strip(), messages,
                     (time.perf_counter() - started) * 1000, False, None)


async def run_script(url: str, lines: list[str], lang: str = "en-US",
                     gap: float = 0.0) -> SimulatedCall:
    async with SimulatedCall(url, lang=lang) as call:
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("[dtmf"):
                await call.dtmf(line[6:].strip(" ]"))
            else:
                reply = await call.say(line)
                _echo("caller", line, reply)
            if gap:
                await asyncio.sleep(gap)
    return call


def _echo(role: str, text: str, reply: Reply) -> None:
    print(f"CALLER  {text}")
    print(f"AGENT   {reply.text or '(silence)'}   [{reply.latency_ms:.0f} ms]")
    if reply.handoff:
        print(f"        handoff -> {json.dumps(reply.handoff, ensure_ascii=False)}")
    print()


async def interactive(url: str, lang: str) -> None:
    async with SimulatedCall(url, lang=lang) as call:
        print("Type what the caller says. Ctrl-D to hang up.\n")
        loop = asyncio.get_running_loop()
        while True:
            try:
                line = await loop.run_in_executor(None, sys.stdin.readline)
            except (KeyboardInterrupt, EOFError):
                break
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            if line.startswith("[dtmf"):
                await call.dtmf(line[6:].strip(" ]"))
                continue
            _echo("caller", line, await call.say(line))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Speak to Spotline without a phone.")
    parser.add_argument("--url", default="ws://127.0.0.1:8000/ws")
    parser.add_argument("--script", help="file with one caller turn per line")
    parser.add_argument("--lang", default="en-US", choices=["en-US", "ko-KR"])
    parser.add_argument("--gap", type=float, default=0.0)
    args = parser.parse_args(argv)

    if args.script:
        lines = open(args.script, encoding="utf-8").read().splitlines()
        asyncio.run(run_script(args.url, lines, args.lang, args.gap))
    else:
        asyncio.run(interactive(args.url, args.lang))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
