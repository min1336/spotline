"""One call, driven message by message — the parts that decide whether a caller stays."""

import asyncio
import json

from spotline.brain import FakeBrain
from spotline.config import Settings
from spotline.core.holds import MemoryHoldBook
from spotline.core.lots import load_feed
from spotline.core.policy import Policy
from spotline.metrics import Metrics
from spotline.session import CallSession, Deps

NOW = 1_797_047_520.0


class Capture:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    async def __call__(self, payload: str) -> None:
        self.messages.append(json.loads(payload))

    @property
    def spoken(self) -> str:
        return " ".join(m["token"] for m in self.messages if m["type"] == "text")


class SlowBrain(FakeBrain):
    def __init__(self, delay: float = 0.2, reply: str | None = None) -> None:
        super().__init__(reply=reply)
        self.delay = delay

    async def phrase(self, action, state):
        await asyncio.sleep(self.delay)
        return self.reply


def make_session(*, brain=None, slow: float = 0.0, **overrides):
    settings = Settings(public_base_url="http://test", hold_minutes=10,
                        silence_nudge_s=slow or 5.0, silence_hangup_s=slow or 5.0,
                        llm_phrase_timeout_ms=200)
    for key, value in overrides.items():
        setattr(settings, key, value)
    metrics = Metrics()
    policy = Policy(load_feed(), MemoryHoldBook(), hold_minutes=10, clock=lambda: NOW)
    deps = Deps(settings=settings, policy=policy, brain=brain or FakeBrain(), metrics=metrics,
                clock=lambda: NOW)
    capture = Capture()
    from spotline.relay import RelayWriter

    session = CallSession(RelayWriter(capture), deps, session_id="VX1", call_sid="CA1",
                          caller_key="caller-1")
    return session, capture, metrics


async def setup(session):
    await session.feed({"type": "setup", "sessionId": "VX1", "callSid": "CA1",
                        "from": "+15550100222", "direction": "inbound"})


async def test_setup_then_prompt_produces_one_talk_cycle():
    session, capture, metrics = make_session()
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "near Hwaseo, two hours",
                        "lang": "en-US", "last": True})
    await asyncio.sleep(0.05)
    texts = [m for m in capture.messages if m["type"] == "text"]
    assert texts
    assert texts[-1]["last"] is True
    assert "Hwaseo" in capture.spoken
    assert metrics.snapshot()["turns"] == 1


async def test_partial_transcripts_are_ignored():
    session, capture, metrics = make_session()
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "near Hwa", "last": False})
    await asyncio.sleep(0.05)
    assert [m for m in capture.messages if m["type"] == "text"] == []
    assert metrics.snapshot()["turns"] == 0


async def test_hold_flow_creates_a_real_hold():
    session, capture, metrics = make_session()
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "near Hwaseo, two hours", "last": True})
    await asyncio.sleep(0.05)
    await session.feed({"type": "prompt", "voicePrompt": "yes", "last": True})
    await asyncio.sleep(0.05)
    assert session.state.hold is not None
    from spotline.core import speak

    assert speak.read_code(session.state.hold.code, "en-US") in capture.spoken
    assert metrics.snapshot()["holds"] == 1


async def test_interrupt_stops_the_reply():
    session, capture, metrics = make_session(brain=SlowBrain(delay=0.3, reply="This reply should never be heard."))
    await setup(session)
    task = asyncio.create_task(session.feed(
        {"type": "prompt", "voicePrompt": "near Hwaseo, two hours", "last": True}))
    await asyncio.sleep(0.05)
    await session.feed({"type": "interrupt", "utteranceUntilInterrupt": "near Hwa",
                        "durationUntilInterruptMs": 120})
    await task
    await asyncio.sleep(0.4)
    assert "never be heard" not in capture.spoken
    assert metrics.snapshot()["events"].get("interrupt") == 1


async def test_silence_gets_a_nudge_then_a_goodbye():
    session, capture, metrics = make_session(slow=0.02)
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "near Hwaseo, two hours", "last": True})
    await asyncio.sleep(0.25)
    assert "still there" in capture.spoken.lower()
    ends = [m for m in capture.messages if m["type"] == "end"]
    assert ends and json.loads(ends[-1]["handoffData"])["reasonCode"] == "silence"


async def test_speaking_cancels_the_silence_timer():
    session, capture, metrics = make_session(slow=0.05)
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "near Hwaseo, two hours", "last": True})
    await asyncio.sleep(0.03)
    await session.feed({"type": "prompt", "voicePrompt": "actually three hours", "last": True})
    await asyncio.sleep(0.02)
    assert metrics.snapshot()["events"].get("silence_nudge") is None


async def test_dtmf_selects_the_second_option():
    session, capture, metrics = make_session()
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "near Hwaseo, two hours", "last": True})
    await asyncio.sleep(0.05)
    second = session.state.offered[1].lot.name
    await session.feed({"type": "dtmf", "digit": "2"})
    await asyncio.sleep(0.05)
    assert session.state.hold is not None
    assert session.state.hold.lot_name == second


async def test_transfer_ends_with_handoff_data():
    session, capture, metrics = make_session()
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "let me speak to a person", "last": True})
    await asyncio.sleep(0.05)
    ends = [m for m in capture.messages if m["type"] == "end"]
    assert ends
    handoff = json.loads(ends[-1]["handoffData"])
    assert handoff["reasonCode"] == "live-agent-handoff"


async def test_model_reply_is_used_when_it_passes_the_guard():
    brain = FakeBrain(reply="Four spaces at Hwaseo Station West — three minutes' walk, "
                            "fifteen hundred won an hour.")
    session, capture, metrics = make_session(brain=brain)
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "near Hwaseo, two hours", "last": True})
    await asyncio.sleep(0.05)
    assert "three minutes" in capture.spoken or "three minutes'" in capture.spoken
    assert metrics.snapshot()["llm_turns"] >= 1


async def test_hallucinating_model_is_replaced_by_the_template():
    brain = FakeBrain(reply="There are forty-two spaces at Seorak Tower, two minutes away.")
    session, capture, metrics = make_session(brain=brain)
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "near Hwaseo, two hours", "last": True})
    await asyncio.sleep(0.05)
    assert "forty-two" not in capture.spoken and "Seorak" not in capture.spoken
    assert metrics.snapshot()["guard_trips"] == 1


async def test_a_broken_model_does_not_break_the_call():
    class Boom(FakeBrain):
        def __init__(self):
            super().__init__()

        async def understand(self, text, state):
            raise RuntimeError("provider down")

        async def phrase(self, action, state):
            raise RuntimeError("provider down")

    session, capture, metrics = make_session(brain=Boom())
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "near Hwaseo, two hours", "last": True})
    await asyncio.sleep(0.05)
    assert "Hwaseo" in capture.spoken


async def test_korean_caller_is_answered_in_korean():
    session, capture, metrics = make_session()
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "화서역 근처에 두 시간 주차할 건데요", "last": True})
    await asyncio.sleep(0.05)
    assert session.state.lang == "ko-KR"
    assert any("\uac00" <= ch <= "\ud7a3" for ch in capture.spoken)
    assert all(m.get("lang") == "ko-KR" for m in capture.messages if m["type"] == "text")


async def test_multi_language_mode_primary_tag_is_understood():
    """With transcriptionLanguage="multi" Twilio sends lang="ko", not "ko-KR".

    The greeting is built in English, so this is the first place a Korean caller
    can be met in Korean; dropping the tag here would answer a Korean driver in
    English for the whole call.
    """
    session, capture, metrics = make_session()
    await setup(session)
    # "2" carries no script of its own: only Twilio's tag says which language
    # the caller is speaking, so this reaches the agent through normalise_lang
    # and nowhere else.
    await session.feed({"type": "prompt", "voicePrompt": "2",
                        "lang": "ko", "last": True})
    await asyncio.sleep(0.05)
    assert session.state.lang == "ko-KR"
    assert all(m.get("lang") == "ko-KR" for m in capture.messages if m["type"] == "text")


async def test_english_primary_tag_keeps_english():
    session, capture, metrics = make_session()
    await setup(session)
    await session.feed({"type": "prompt", "voicePrompt": "yes please",
                        "lang": "en", "last": True})
    await asyncio.sleep(0.05)
    assert session.state.lang == "en-US"


async def test_a_call_that_runs_too_long_ends_politely():
    clock = {"now": NOW}
    settings = Settings(public_base_url="http://test", max_call_s=60,
                        silence_hangup_s=5.0, silence_nudge_s=5.0)
    metrics = Metrics()
    policy = Policy(load_feed(), MemoryHoldBook(), hold_minutes=10,
                    clock=lambda: clock["now"])
    deps = Deps(settings=settings, policy=policy, brain=FakeBrain(), metrics=metrics,
                clock=lambda: clock["now"])
    capture = Capture()
    from spotline.relay import RelayWriter

    session = CallSession(RelayWriter(capture), deps, session_id="VX1", call_sid="CA1",
                          caller_key="k")
    clock["now"] = NOW + 120
    await session.feed({"type": "prompt", "voicePrompt": "near Hwaseo", "last": True})
    await asyncio.sleep(0.05)
    ends = [m for m in capture.messages if m["type"] == "end"]
    assert ends and json.loads(ends[-1]["handoffData"])["reasonCode"] == "max-duration"
    assert session.closed


async def test_garbage_message_does_not_kill_the_session():
    session, capture, metrics = make_session()
    await setup(session)
    await session.feed("not json")
    await session.feed({"type": "tokens-played", "tokens": ["x"]})
    await session.feed({"type": "prompt", "voicePrompt": "hi", "last": True})
    await asyncio.sleep(0.05)
    assert capture.messages
    assert metrics.snapshot()["events"].get("event") == 1


async def test_every_outgoing_message_is_protocol_valid():
    from spotline import relay

    session, capture, metrics = make_session()
    await setup(session)
    for text in ["near Hwaseo, two hours", "yes", "the gate won't open", "yes"]:
        await session.feed({"type": "prompt", "voicePrompt": text, "last": True})
        await asyncio.sleep(0.05)
    assert capture.messages
    for message in capture.messages:
        relay.validate(message)  # raises ProtocolError on anything invalid
