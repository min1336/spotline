"""Wire protocol: nothing leaves this server that Twilio would reject.

Twilio ends the call on 64101 (invalid parameter) and drops the socket after ten
malformed messages. These tests are the reason that cannot happen here.
"""

import json

import pytest

from spotline import relay


def test_text_message_minimum_shape():
    message = relay.text("Hello there.", last=True)
    assert message == {"type": "text", "token": "Hello there.", "last": True}


def test_text_with_language_and_interruptible():
    message = relay.text("안녕하세요", last=False, lang="ko-KR", interruptible=True)
    assert message["lang"] == "ko-KR"
    assert message["interruptible"] is True


def test_unknown_field_is_refused():
    with pytest.raises(relay.ProtocolError):
        relay.validate({"type": "text", "token": "hi", "last": True, "confidence": 0.9})


def test_missing_token_is_refused():
    with pytest.raises(relay.ProtocolError):
        relay.validate({"type": "text", "last": True})


def test_empty_token_is_refused():
    with pytest.raises(relay.ProtocolError):
        relay.text("", last=True)


def test_interruptible_must_be_boolean():
    with pytest.raises(relay.ProtocolError):
        relay.validate({"type": "text", "token": "hi", "interruptible": "yes"})


def test_bad_language_tag_is_refused():
    with pytest.raises(relay.ProtocolError):
        relay.text("hi", last=True, lang="korean")


def test_multilingual_tag_is_allowed():
    assert relay.text("hi", last=True, lang="multi")["lang"] == "multi"


def test_end_with_json_handoff():
    message = relay.end({"reasonCode": "gate-trouble", "hold_code": "4821"})
    assert json.loads(message["handoffData"])["hold_code"] == "4821"


def test_end_with_broken_handoff_is_refused():
    with pytest.raises(relay.ProtocolError):
        relay.validate({"type": "end", "handoffData": "{not json"})


def test_send_digits_validation():
    assert relay.send_digits("9ww1")["digits"] == "9ww1"
    with pytest.raises(relay.ProtocolError):
        relay.send_digits("nine")


def test_language_switch_needs_a_language():
    with pytest.raises(relay.ProtocolError):
        relay.validate({"type": "language"})
    assert relay.switch_language("ko-KR")["ttsLanguage"] == "ko-KR"


def test_play_validation():
    assert relay.play("https://example.com/ding.mp3")["type"] == "play"


@pytest.mark.asyncio
async def test_writer_sends_json_and_keeps_a_copy():
    sent = []

    async def sink(payload: str) -> None:
        sent.append(json.loads(payload))

    writer = relay.RelayWriter(sink)
    await writer.say("Four spaces.", last=True, lang="en-US")
    await writer.hang_up({"reasonCode": "silence"})
    assert sent[0]["token"] == "Four spaces."
    assert sent[1]["type"] == "end"
    assert len(writer.sent) == 2
