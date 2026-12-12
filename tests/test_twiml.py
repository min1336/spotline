"""TwiML: every document this server can emit, linted against Twilio's schema."""

import xml.etree.ElementTree as ET

import pytest

from spotline import twiml
from spotline.config import Settings


@pytest.fixture()
def settings():
    return Settings(public_base_url="https://spotline.example", twilio_auth_token="x",
                    operator_number="+82310000001")


def test_connect_document_is_well_formed(settings):
    xml = twiml.connect_response(settings, "Hello. Where are you headed?")
    ET.fromstring(xml)  # raises if malformed
    assert twiml.lint_twiml(xml) == []


def test_connect_points_at_the_websocket(settings):
    xml = twiml.connect_response(settings, "hi")
    assert 'url="wss://spotline.example/ws"' in xml
    assert 'action="https://spotline.example/twilio/connect-action"' in xml


def test_connect_declares_both_languages(settings):
    settings.stt_language = "multi"
    xml = twiml.connect_response(settings, "hi")
    assert '<Language code="ko-KR"' in xml
    assert '<Language code="en-US"' in xml
    assert twiml.lint_twiml(xml) == []


def test_greeting_is_escaped(settings):
    xml = twiml.connect_response(settings, 'Kim & "Friends" <lot>')
    assert "&amp;" in xml
    ET.fromstring(xml)
    assert twiml.lint_twiml(xml) == []


def test_english_only_mode_omits_korean(settings):
    settings.stt_language = "en-US"
    settings.greeting_lang = "en-US"
    xml = twiml.connect_response(settings, "hi")
    assert "ko-KR" not in xml


def test_the_greeting_can_be_interrupted_by_speech(settings):
    """A judge who starts talking over the greeting must not be ignored.

    "dtmf" here would drop the caller's first sentence: with
    reportInputDuringAgentSpeech=none, nothing said while the agent is speaking
    reaches the server.
    """
    xml = twiml.connect_response(settings, "hi")
    assert 'welcomeGreetingInterruptible="any"' in xml


def test_keypad_still_arrives_while_the_agent_is_speaking(settings):
    xml = twiml.connect_response(settings, "hi")
    assert 'reportInputDuringAgentSpeech="dtmf"' in xml
    assert 'dtmfDetection="true"' in xml


def test_hints_can_be_emptied_without_a_code_change(settings):
    settings.hints = ""
    xml = twiml.connect_response(settings, "hi")
    assert "hints=" not in xml
    assert twiml.lint_twiml(xml) == []


def test_fallback_says_something_and_hangs_up():
    xml = twiml.fallback_response("Sorry, we are having trouble.")
    assert "<Say" in xml and "<Hangup" in xml
    assert twiml.lint_twiml(xml) == []


def test_handoff_dials_the_operator_with_a_whisper(settings):
    xml = twiml.handoff_response(settings, {"hold_code": "4821",
                                            "lot_name": "Hwaseo Station West",
                                            "issue": "barrier gate", "lang": "en-US"})
    assert "+82310000001" in xml
    assert "whisper" in xml
    assert "code=4821" in xml
    assert twiml.lint_twiml(xml) == []


def test_handoff_without_operator_degrades_to_a_message(settings):
    settings.operator_number = ""
    xml = twiml.handoff_response(settings, {"hold_code": "4821"}, "en-US")
    assert "<Dial" not in xml
    assert "<Say" in xml
    assert twiml.lint_twiml(xml) == []


def test_whisper_names_the_code_and_the_lot(settings):
    xml = twiml.whisper_response({"hold_code": "4821", "lot_name": "Hwaseo Station West",
                                  "issue": "barrier gate"}, "en-US")
    assert "4821" in xml and "Hwaseo Station West" in xml
    assert twiml.lint_twiml(xml) == []


def test_whisper_in_korean(settings):
    xml = twiml.whisper_response({"hold_code": "4821", "lot_name": "화서역 서편"}, "ko-KR")
    assert 'language="ko-KR"' in xml


def test_lint_catches_a_misspelled_attribute():
    broken = ('<?xml version="1.0" encoding="UTF-8"?><Response><Connect>'
              '<ConversationRelay url="wss://x/ws" welcomeGreetin="hi" /></Connect></Response>')
    problems = twiml.lint_twiml(broken)
    assert any("welcomeGreetin" in p for p in problems)


def test_lint_catches_missing_url():
    broken = ('<?xml version="1.0" encoding="UTF-8"?><Response><Connect>'
              "<ConversationRelay /></Connect></Response>")
    assert any("url" in p for p in twiml.lint_twiml(broken))


def test_lint_catches_unknown_element():
    broken = '<?xml version="1.0"?><Response><Connect><Relay url="wss://x"/></Connect></Response>'
    assert any("Relay" in p for p in twiml.lint_twiml(broken))


def test_ivr_document_is_valid(settings):
    xml = twiml.ivr_response(settings, "Line trouble.")
    assert twiml.lint_twiml(xml) == []
