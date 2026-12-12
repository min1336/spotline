"""The HTTP surface a judge or Twilio touches."""

import base64
import hashlib
import hmac
import json
import xml.etree.ElementTree as ET

import pytest
from starlette.testclient import TestClient

from spotline import twiml
from spotline.config import Settings
from spotline.main import create_app


def build(**overrides):
    settings = Settings(public_base_url="https://spotline.example",
                        twilio_auth_token="test-token", admin_token="secret",
                        operator_number="+82310000001", demo_mode=True)
    for key, value in overrides.items():
        setattr(settings, key, value)
    settings.db_path = ":memory:"
    return create_app(settings), settings


@pytest.fixture()
def client():
    app, settings = build()
    return TestClient(app), settings


def sign(settings, path, params):
    payload = settings.public_base_url + path + "".join(f"{k}{v}" for k, v in sorted(params.items()))
    digest = hmac.new(settings.twilio_auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def test_inbound_call_returns_conversation_relay(client):
    http, settings = client
    response = http.post("/voice", data={"From": "+15550100222", "To": "+12025550100",
                                         "CallSid": "CA1"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/xml")
    root = ET.fromstring(response.text)
    relay = root.find("./Connect/ConversationRelay")
    assert relay is not None
    assert relay.get("url") == "wss://spotline.example/ws"
    assert "spaces at" in relay.get("welcomeGreeting")
    assert twiml.lint_twiml(response.text) == []


def test_signature_warn_mode_still_answers(client):
    http, settings = client
    settings.signature_mode = "warn"
    response = http.post("/voice", data={"From": "+82", "CallSid": "CA2"},
                         headers={"X-Twilio-Signature": "wrong"})
    assert response.status_code == 200
    assert http.get("/metrics").json()["events"].get("signature_mismatch") == 1


def test_signature_enforce_mode_refuses(client):
    http, settings = client
    settings.signature_mode = "enforce"
    response = http.post("/voice", data={"From": "+82", "CallSid": "CA3"},
                         headers={"X-Twilio-Signature": "wrong"})
    assert response.status_code == 403


def test_signature_enforce_accepts_a_real_one(client):
    http, settings = client
    settings.signature_mode = "enforce"
    params = {"From": "+15550100222", "CallSid": "CA4"}
    response = http.post("/voice", data=params,
                         headers={"X-Twilio-Signature": sign(settings, "/voice", params)})
    assert response.status_code == 200


def test_healthz_reports_a_clean_twiml_and_no_secrets(client):
    http, settings = client
    body = http.get("/healthz").json()
    assert body["ok"] is True
    assert body["twiml_lint"] == []
    assert "test-token" not in json.dumps(body)


def test_metrics_endpoint(client):
    http, settings = client
    http.post("/voice", data={"From": "+15550100222", "CallSid": "CA5"})
    body = http.get("/metrics").json()
    assert body["events"].get("inbound") == 1
    assert "first_token_ms" in body


def test_holds_requires_a_token(client):
    http, settings = client
    assert http.get("/holds").status_code == 401
    assert http.get("/holds", headers={"x-admin-token": "secret"}).status_code == 200


def test_holds_is_closed_when_no_token_is_configured():
    app, settings = build(admin_token="")
    settings.db_path = ":memory:"
    http = TestClient(app)
    assert http.get("/holds").status_code == 503


def test_trigger_requires_a_token(client):
    http, settings = client
    assert http.post("/trigger", json={"to": "+12025550100"}).status_code == 401


def test_trigger_refuses_a_bad_number(client):
    http, settings = client
    response = http.post("/trigger", json={"to": "12"}, headers={"x-admin-token": "secret"})
    assert response.status_code == 400


def test_trigger_refuses_a_disallowed_country(client):
    http, settings = client
    response = http.post("/trigger", json={"to": "+447700900000"},
                         headers={"x-admin-token": "secret"})
    assert response.status_code == 403


def test_trigger_without_twilio_credentials_fails_cleanly(client):
    http, settings = client
    response = http.post("/trigger", json={"to": "+12025550100"},
                         headers={"x-admin-token": "secret"})
    assert response.status_code == 502
    assert response.json()["error"]


def test_connect_action_hands_off_to_the_operator(client):
    http, settings = client
    handoff = json.dumps({"reasonCode": "gate-trouble", "hold_code": "4821",
                          "lot_name": "Hwaseo Station West", "issue": "barrier gate",
                          "lang": "en-US"})
    response = http.post("/twilio/connect-action", data={"HandoffData": handoff})
    assert "+82310000001" in response.text
    assert "4821" in response.text
    assert twiml.lint_twiml(response.text) == []


def test_connect_action_after_a_normal_call_says_nothing_more(client):
    http, settings = client
    response = http.post("/twilio/connect-action", data={})
    assert "<Dial" not in response.text
    assert "<Hangup" in response.text
    assert twiml.lint_twiml(response.text) == []


@pytest.mark.parametrize("reason", ["silence", "caller-done"])
def test_saying_thanks_never_rings_the_attendant(client, reason):
    http, settings = client
    handoff = json.dumps({"reasonCode": reason, "hold_code": "4821"})
    response = http.post("/twilio/connect-action", data={"HandoffData": handoff})
    assert "<Dial" not in response.text
    assert "<Hangup" in response.text


def test_whisper_endpoint(client):
    http, settings = client
    response = http.post("/twilio/whisper?code=4821&lot=Hwaseo%20Station%20West&issue=gate")
    assert "4821" in response.text
    assert twiml.lint_twiml(response.text) == []


def test_landing_page_is_self_contained(client):
    http, settings = client
    body = http.get("/").text
    assert "Spotline" in body
    assert "/metrics" in body
    assert "http://" not in body.replace("http://www.w3.org", "")


def test_robots_keeps_crawlers_off_private_routes(client):
    http, settings = client
    assert "Disallow: /trigger" in http.get("/robots.txt").text


def test_websocket_call_round_trip():
    app, settings = build()
    with TestClient(app) as http:
        with http.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"type": "setup", "sessionId": "VX9", "callSid": "CA9",
                                     "from": "+15550100222", "direction": "inbound"}))
            ws.send_text(json.dumps({"type": "prompt",
                                     "voicePrompt": "near Hwaseo for two hours",
                                     "lang": "en-US", "last": True}))
            messages = []
            while True:
                message = json.loads(ws.receive_text())
                messages.append(message)
                if message.get("type") == "text" and message.get("last"):
                    break
            assert messages[-1]["last"] is True
            assert any("Hwaseo" in m.get("token", "") for m in messages)
