"""HTTP surface: the number, the WebSocket, the hand-off, and the honest status page."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any
from urllib.parse import parse_qsl

import httpx
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response

from . import twiml
from .brain import Brain, BrainConfig
from .config import Settings
from .core.lots import load_feed
from .core.policy import Policy, welcome_greeting
from .metrics import Metrics
from .relay import RelayWriter
from .session import CallSession, Deps
from .store import SqliteStore

STARTED_AT = time.time()

# Reason codes from session.py that mean "a human is needed".
TRANSFER_REASONS = {"gate-trouble", "live-agent-handoff"}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(title="Spotline", version="1.0.0", docs_url=None, redoc_url=None)

    feed = load_feed(settings.data_path)
    store = SqliteStore(settings.db_path)
    metrics = Metrics()
    brain = Brain(BrainConfig.from_env())
    policy = Policy(feed, store, hold_minutes=settings.hold_minutes)

    sessions: dict[str, CallSession] = {}
    trigger_hits: dict[str, list[float]] = {}

    deps = Deps(settings=settings, policy=policy, brain=brain, metrics=metrics,
                persist=store.save_session)

    app.state.settings = settings
    app.state.store = store
    app.state.feed = feed
    app.state.metrics = metrics
    app.state.brain = brain
    app.state.policy = policy
    app.state.sessions = sessions

    # ------------------------------------------------------------ security
    def signature_ok(request_url: str, params: dict[str, str], signature: str | None) -> bool | None:
        if settings.signature_mode == "off":
            return None
        if not settings.twilio_auth_token:
            return None
        if not signature:
            return False
        payload = request_url + "".join(f"{k}{v}" for k, v in sorted(params.items()))
        digest = hmac.new(settings.twilio_auth_token.encode(), payload.encode(),
                          hashlib.sha1).digest()
        expected = base64.b64encode(digest).decode()
        return hmac.compare_digest(expected, signature)

    async def read_params(request: Request) -> dict[str, str]:
        """Twilio posts form-encoded webhooks; parsed with the stdlib to keep the
        container free of a multipart dependency that only this line needs."""
        raw = await request.body()
        if request.headers.get("content-type", "").startswith("application/json"):
            try:
                body = json.loads(raw or b"{}")
                return {str(k): str(v) for k, v in (body or {}).items()}
            except (json.JSONDecodeError, AttributeError):
                return {}
        pairs = parse_qsl(raw.decode("utf-8", "replace"), keep_blank_values=True)
        return dict(pairs)

    def guard_request(request: Request, path: str, params: dict[str, str]) -> bool:
        """Returns False when a call must be refused. warn mode logs and continues."""
        url = settings.public_base_url + path
        verdict = signature_ok(url, params, request.headers.get("x-twilio-signature"))
        if verdict is None or verdict is True:
            return True
        metrics.record("signature_mismatch", path=path)
        return settings.signature_mode != "enforce"

    @app.middleware("http")
    async def add_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["x-spotline"] = "ok"
        response.headers["cache-control"] = "no-store"
        return response

    # -------------------------------------------------------------- inbound
    @app.post("/voice")
    async def voice(request: Request) -> Response:
        params = await read_params(request)
        if not guard_request(request, "/voice", params):
            return Response(twiml.fallback_response("This number is not accepting calls."),
                            media_type="application/xml", status_code=403)
        caller = params.get("From", "")
        caller_key = store.caller_key(caller)
        try:
            store.note_call(caller_key)
        except Exception:  # noqa: BLE001
            metrics.record("error", code="store")
        active = []
        try:
            active = store.active_for_callers(caller_key)
        except Exception:  # noqa: BLE001
            pass
        greeting = welcome_greeting(feed, now=time.time(), lang=settings.greeting_lang,
                                    returning=active[0] if active else None)
        metrics.record("inbound", returning=bool(active))
        return Response(twiml.connect_response(settings, greeting),
                        media_type="application/xml")

    # ------------------------------------------------------------- hand-off
    @app.api_route("/twilio/connect-action", methods=["GET", "POST"])
    async def connect_action(request: Request) -> Response:
        params = await read_params(request)
        handoff_raw = params.get("HandoffData") or params.get("handoffData") or ""
        handoff: dict[str, Any] = {}
        if handoff_raw:
            try:
                handoff = json.loads(handoff_raw)
            except json.JSONDecodeError:
                metrics.record("error", code="handoff_parse")
        reason = str(handoff.get("reasonCode") or "")
        # Only a real problem goes to a human. "The caller said thanks" and "the
        # caller went quiet" both end the call here — ringing the attendant at
        # that moment would be the worst possible behaviour, and it is the bug
        # this branch exists to prevent.
        if reason in TRANSFER_REASONS:
            metrics.record("handoff", reason=reason)
            return Response(twiml.handoff_response(settings, handoff,
                                                   handoff.get("lang", "en-US")),
                            media_type="application/xml")
        metrics.record("call_finished", reason=reason or "unknown")
        return Response(twiml.hangup_response(), media_type="application/xml")

    @app.api_route("/twilio/whisper", methods=["GET", "POST"])
    async def whisper(request: Request) -> Response:
        params = dict(request.query_params)
        params.update(await read_params(request))
        handoff = {"hold_code": params.get("code", ""), "lot_name": params.get("lot", ""),
                   "issue": params.get("issue", "help")}
        return Response(twiml.whisper_response(handoff, params.get("lang", "en-US")),
                        media_type="application/xml")

    @app.api_route("/twilio/ivr", methods=["GET", "POST"])
    async def ivr(request: Request) -> Response:
        params = await read_params(request)
        digit = params.get("Digits", "")
        if digit == "2" and settings.operator_number:
            return Response(twiml.ivr_response(settings, "Connecting you to the lot office."),
                            media_type="application/xml")
        return Response(twiml.fallback_response(
            "Thanks. We will call you back within ten minutes."), media_type="application/xml")

    # ------------------------------------------------------------ websocket
    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        verdict = signature_ok(settings.ws_url, {}, ws.headers.get("x-twilio-signature"))
        if verdict is False and settings.signature_mode == "enforce":
            await ws.close(code=1008)
            return
        if verdict is False:
            metrics.record("signature_mismatch", path="/ws")
        await ws.accept()

        async def send(payload: str) -> None:
            await ws.send_text(payload)

        writer = RelayWriter(send)
        session: CallSession | None = None
        try:
            while True:
                raw = await ws.receive_text()
                if session is None:
                    try:
                        first = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if first.get("type") != "setup":
                        continue
                    sid = str(first.get("sessionId") or "")
                    restored = None
                    if first.get("connectionType") == "reconnect" and sid:
                        restored = store.load_session(sid)
                    session = CallSession(
                        writer, deps,
                        session_id=sid,
                        call_sid=str(first.get("callSid") or ""),
                        caller_key=store.caller_key(str(first.get("from") or "")),
                        restored=restored,
                    )
                    sessions[sid] = session
                    await session.feed(first)
                else:
                    await session.feed(raw)
        except WebSocketDisconnect:
            pass
        except Exception as exc:  # noqa: BLE001
            metrics.record("error", code="ws", detail=str(exc)[:120])
        finally:
            if session:
                await session.close()
                metrics.record("call_end", outcome="closed" if session.closed else "dropped")
                try:
                    store.close_call(session.state.call_sid, lang=session.state.lang,
                                     outcome="closed" if session.closed else "dropped",
                                     turns=len(session.state.turns), first_audio_ms=None,
                                     started_at=session.started_at)
                except Exception:  # noqa: BLE001
                    pass
                sessions.pop(session.state.session_id, None)

    # --------------------------------------------------------------- status
    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        lint = twiml.lint_twiml(twiml.connect_response(
            settings, welcome_greeting(feed, now=time.time(), lang=settings.greeting_lang)))
        ok = not lint and (settings.public_base_url.startswith("https://") or settings.demo_mode)
        return JSONResponse({
            "ok": ok,
            "version": "1.0.0",
            "uptime_s": round(time.time() - STARTED_AT, 1),
            "config": settings.describe(),
            "brain": {"provider": brain.cfg.provider, "model": brain.cfg.model,
                      "enabled": brain.enabled},
            "feed": {"lots": len(feed.lots), "synthetic": True,
                     "stale_after_s": feed.stale_after_seconds},
            "twiml_lint": lint,
            "active_sessions": len(sessions),
            "metrics": metrics.snapshot(),
        })

    @app.get("/metrics")
    async def metrics_endpoint() -> JSONResponse:
        return JSONResponse(metrics.snapshot())

    @app.get("/holds")
    async def holds(request: Request) -> JSONResponse:
        token = request.headers.get("x-admin-token") or request.query_params.get("token")
        if not settings.admin_token:
            # Without a token this endpoint would publish live gate codes.
            return JSONResponse({"error": "ADMIN_TOKEN not configured"}, status_code=503)
        if token != settings.admin_token:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return JSONResponse({"holds": store.active_holds()})

    # -------------------------------------------------------------- outbound
    @app.post("/trigger")
    async def trigger(request: Request) -> JSONResponse:
        """Optional outbound trigger, so a judge can ask the agent to call them."""
        token = request.headers.get("x-admin-token") or request.query_params.get("token")
        if not settings.admin_token or token != settings.admin_token:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        if not settings.allow_outbound:
            return JSONResponse({"error": "outbound disabled"}, status_code=403)
        body = await request.json()
        to = str(body.get("to") or "").strip()
        if not to.startswith("+") or not to[1:].isdigit() or not (8 <= len(to) <= 16):
            return JSONResponse({"error": "bad number"}, status_code=400)
        country = _country_of(to)
        if country not in settings.outbound_allow_countries:
            return JSONResponse({"error": f"country {country} not allowed"}, status_code=403)
        ip = request.client.host if request.client else "?"
        now = time.time()
        hits = [t for t in trigger_hits.get(ip, []) if now - t < 3600]
        if len(hits) >= 3:
            return JSONResponse({"error": "rate limited"}, status_code=429)
        trigger_hits[ip] = hits + [now]

        sid, status = await _place_call(settings, to)
        metrics.record("outbound_trigger", status=str(status))
        if not sid:
            return JSONResponse({"error": "twilio rejected the call", "status": status},
                                status_code=502)
        return JSONResponse({"ok": True, "sid": sid})

    # ---------------------------------------------------------------- pages
    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        number = os.getenv("DISPLAY_NUMBER", "")
        return _landing_page(number, settings)

    @app.get("/robots.txt", response_class=PlainTextResponse)
    async def robots() -> str:
        return "User-agent: *\nDisallow: /holds\nDisallow: /metrics\nDisallow: /trigger\n"

    return app


def _country_of(number: str) -> str:
    if number.startswith("+1"):
        return "US"
    if number.startswith("+82"):
        return "KR"
    return "??"


async def _place_call(settings: Settings, to: str) -> tuple[str | None, int]:
    sid = os.getenv("TWILIO_ACCOUNT_SID", "")
    token = settings.twilio_auth_token
    from_number = os.getenv("TWILIO_NUMBER", "")
    if not (sid and token and from_number):
        return None, 0
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json"
    data = {"To": to, "From": from_number,
            "Url": settings.public_base_url + "/voice?outbound=1",
            "Method": "POST", "MachineDetection": "Enable",
            "Timeout": "25"}
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(url, data=data, auth=(sid, token))
    if resp.status_code >= 300:
        return None, resp.status_code
    return resp.json().get("sid"), resp.status_code


def _landing_page(number: str, settings: Settings) -> str:
    shown = number or "the number you registered"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Spotline — parking, answered</title>
<style>
 :root{{--ink:#0b1020;--paper:#f7f5ef;--accent:#0f7b5f}}
 body{{margin:0;font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
   background:var(--paper);color:var(--ink)}}
 main{{max-width:680px;margin:0 auto;padding:48px 22px 80px}}
 h1{{font-size:34px;line-height:1.15;margin:0 0 8px}}
 p.lede{{font-size:18px;color:#41485c;margin:0 0 28px}}
 .num{{display:inline-block;font:600 28px/1 ui-monospace,SFMono-Regular,Menlo,monospace;
   background:var(--ink);color:#fff;padding:16px 20px;border-radius:14px;letter-spacing:.5px}}
 ol{{padding-left:20px}} li{{margin:6px 0}}
 .say{{background:#fff;border:1px solid #e3dfd3;border-radius:14px;padding:16px 18px;margin:14px 0}}
 .say code{{font:14px ui-monospace,Menlo,monospace}}
 footer{{margin-top:44px;font-size:13px;color:#6b7280}}
 a{{color:var(--accent)}}
</style></head>
<body><main>
<h1>Don't circle the block.<br>Call the line.</h1>
<p class="lede">Spotline is a voice agent for a parking operator. It answers on the first ring,
knows which lots have space right now, and holds you one with a gate code — in English or Korean.</p>
<p>Call <span class="num">{shown}</span></p>
<h2>What to say</h2>
<div class="say"><code>"I'm near Hwaseo Station, about two hours, I have an SUV with a roof box."</code></div>
<div class="say"><code>"화서역 근처에 두 시간 주차할 건데, 루프박스 있는 SUV예요."</code></div>
<ol>
 <li>It offers the best space that actually fits your car — and says so when the count is stale.</li>
 <li>Say <em>yes</em> and it holds the space for ten minutes and reads you the barrier code.</li>
 <li>Interrupt it mid-sentence, change your mind, or press 1 / 2 on the keypad. It re-plans.</li>
 <li>If the barrier will not open, it transfers you to the attendant with your code already whispered ahead.</li>
</ol>
<p>Live measurements: <a href="/metrics">/metrics</a> · health: <a href="/healthz">/healthz</a></p>
<footer>Demo inventory is synthetic. No real customer, operator or vehicle data is stored or served.</footer>
</main></body></html>"""


app = create_app()
