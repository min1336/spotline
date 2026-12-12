"""Conversation Relay wire protocol — outbound direction, strictly typed.

Twilio ends the call for some of our mistakes (64101 invalid parameter) and closes
the socket after ten malformed messages (64105/64107). A demo agent that dies at
minute two because a key was misspelled is the most common way a voice hackathon
entry scores zero, so every message this server sends is built by a function here
and validated before it is written to the socket.

Field sets below are taken from Twilio's documented schemas; ``validate`` rejects
unknown keys rather than trusting them to be ignored.
"""

from __future__ import annotations

import json
import re
from typing import Any, Awaitable, Callable

LANG_RE = re.compile(r"^(?:[a-z]{2,3}(?:-[A-Z]{2})?|multi)$")
DIGITS_RE = re.compile(r"^[0-9w#*]+$")

SCHEMAS: dict[str, dict[str, Any]] = {
    "text": {
        "required": {"type", "token"},
        "optional": {"last", "lang", "interruptible", "preemptible"},
        "bool": {"last", "interruptible", "preemptible"},
        "str": {"token", "lang"},
    },
    "play": {
        "required": {"type", "source"},
        "optional": {"loop", "preemptible", "interruptible"},
        "bool": {"preemptible", "interruptible"},
        "str": {"source"},
    },
    "sendDigits": {
        "required": {"type", "digits"},
        "optional": set(),
        "bool": set(),
        "str": {"digits"},
    },
    "language": {
        "required": {"type"},
        "optional": {"ttsLanguage", "transcriptionLanguage", "hints", "ttsProvider",
                     "voice", "transcriptionProvider", "speechModel"},
        "bool": set(),
        "str": {"ttsLanguage", "transcriptionLanguage", "hints", "ttsProvider", "voice",
                "transcriptionProvider", "speechModel"},
    },
    "end": {
        "required": {"type"},
        "optional": {"handoffData"},
        "bool": set(),
        "str": {"handoffData"},
    },
}


class ProtocolError(ValueError):
    pass


def validate(message: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(message, dict):
        raise ProtocolError("message must be an object")
    kind = message.get("type")
    schema = SCHEMAS.get(kind)
    if schema is None:
        raise ProtocolError(f"unknown message type {kind!r}")
    allowed = schema["required"] | schema["optional"]
    unknown = set(message) - allowed
    if unknown:
        raise ProtocolError(f"unknown fields for {kind}: {sorted(unknown)}")
    missing = schema["required"] - set(message)
    if missing:
        raise ProtocolError(f"missing fields for {kind}: {sorted(missing)}")
    for key in schema["bool"] & set(message):
        if not isinstance(message[key], bool):
            raise ProtocolError(f"{kind}.{key} must be a boolean")
    for key in schema["str"] & set(message):
        value = message[key]
        if not isinstance(value, str):
            raise ProtocolError(f"{kind}.{key} must be a string")
        if value == "" and key != "hints":
            raise ProtocolError(f"{kind}.{key} must not be empty")
    if kind == "text":
        token = message["token"]
        if len(token) > 4000:
            raise ProtocolError("token too long")
        lang = message.get("lang")
        if lang is not None and not LANG_RE.match(lang):
            raise ProtocolError(f"bad lang tag {lang!r}")
    if kind == "sendDigits" and not DIGITS_RE.match(message["digits"]):
        raise ProtocolError("digits must match [0-9w#*]+")
    if kind == "language":
        langs = [k for k in ("ttsLanguage", "transcriptionLanguage") if message.get(k)]
        if not langs:
            raise ProtocolError("language message needs ttsLanguage or transcriptionLanguage")
        for key in langs:
            if not LANG_RE.match(message[key]):
                raise ProtocolError(f"bad lang tag {message[key]!r}")
    if kind == "end" and "handoffData" in message:
        try:
            json.loads(message["handoffData"])
        except json.JSONDecodeError as exc:
            # A non-JSON handoff string is legal for Twilio but unreadable for us
            # on the action callback; refuse it here instead of failing silently.
            raise ProtocolError("handoffData must be JSON-encoded") from exc
    return message


def text(token: str, last: bool = False, lang: str | None = None,
         interruptible: bool | None = None, preemptible: bool | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {"type": "text", "token": token, "last": bool(last)}
    if lang:
        message["lang"] = lang
    if interruptible is not None:
        message["interruptible"] = bool(interruptible)
    if preemptible is not None:
        message["preemptible"] = bool(preemptible)
    return validate(message)


def play(source: str, loop: int = 1, interruptible: bool | None = None) -> dict[str, Any]:
    return validate({"type": "play", "source": source, "loop": int(loop),
                     **({"interruptible": bool(interruptible)} if interruptible is not None else {})})


def send_digits(digits: str) -> dict[str, Any]:
    return validate({"type": "sendDigits", "digits": digits})


def switch_language(tts_language: str, transcription_language: str | None = None,
                    hints: str | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {"type": "language", "ttsLanguage": tts_language}
    if transcription_language:
        message["transcriptionLanguage"] = transcription_language
    if hints:
        message["hints"] = hints
    return validate(message)


def end(handoff: dict[str, Any] | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {"type": "end"}
    if handoff is not None:
        message["handoffData"] = json.dumps(handoff, ensure_ascii=False)
    return validate(message)


class RelayWriter:
    """Sends validated messages and keeps a copy for the transcript/metrics."""

    def __init__(self, send: Callable[[str], Awaitable[None]]) -> None:
        self._send = send
        self.sent: list[dict[str, Any]] = []

    async def write(self, message: dict[str, Any]) -> None:
        validate(message)
        self.sent.append(message)
        await self._send(json.dumps(message, ensure_ascii=False))

    async def say(self, chunk: str, last: bool, lang: str | None = None) -> None:
        await self.write(text(chunk, last=last, lang=lang, interruptible=True))

    async def hang_up(self, handoff: dict[str, Any] | None = None) -> None:
        await self.write(end(handoff))
