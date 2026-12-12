"""Environment-driven settings, with defaults that are safe on a live hotline."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_HINTS = ("Hwaseo, Paldalmun, Ingye, Maesan, Suwon Station, roof box, EV charger, "
                 "disabled bay, hold, code, gate, barrier")


def load_dotenv(path: str | Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines if the file exists. Real environment variables win.

    Ten lines instead of a dependency, because `.env.example` is useless if
    copying it does nothing.
    """
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError:
        return
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


@dataclass
class Settings:
    public_base_url: str = "http://localhost:8000"
    twilio_auth_token: str = ""
    signature_mode: str = "warn"           # off | warn | enforce
    greeting_lang: str = "en-US"
    default_lang: str = "en-US"

    tts_provider_en: str = "ElevenLabs"
    voice_en: str = "UgBBYS2sOqTuMpoF3BR0-v4"
    tts_provider_ko: str = "Amazon"
    voice_ko: str = "Seoyeon-Neural"
    transcription_provider: str = "Deepgram"
    stt_language: str = "multi"            # multi | en-US | ko-KR
    turn_detection: bool = True
    speech_timeout_ms: int = 1200
    interrupt_sensitivity: str = "medium"
    echo_filter: bool = True
    dtmf: bool = True
    reconnect: bool = True
    # "any" so a judge who starts talking over the greeting is not ignored; only
    # the first five seconds are at risk either way.
    greeting_interruptible: str = "any"
    hints: str = ("Hwaseo, Paldalmun, Ingye, Maesan, Suwon Station, roof box, EV charger, "
                  "disabled bay, hold, code, gate, barrier")

    hold_minutes: int = 10
    silence_nudge_s: float = 7.0
    silence_hangup_s: float = 7.0
    llm_phrase_timeout_ms: int = 2500
    max_call_s: int = 900
    operator_number: str = ""
    operator_name: str = "the lot attendant"

    admin_token: str = ""
    allow_outbound: bool = True
    outbound_allow_countries: tuple[str, ...] = ("US", "CA", "KR")

    data_path: Path = ROOT / "data" / "lots.json"
    db_path: str = str(ROOT / "var" / "spotline.db")
    demo_mode: bool = True

    extra: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        return cls(
            public_base_url=(os.getenv("PUBLIC_BASE_URL") or "http://localhost:8000").rstrip("/"),
            twilio_auth_token=os.getenv("TWILIO_AUTH_TOKEN", ""),
            signature_mode=(os.getenv("SIGNATURE_MODE") or "warn").lower(),
            greeting_lang=os.getenv("GREETING_LANG") or "en-US",
            default_lang=os.getenv("DEFAULT_LANG") or "en-US",
            tts_provider_en=os.getenv("TTS_PROVIDER_EN") or "ElevenLabs",
            voice_en=os.getenv("VOICE_EN") or "UgBBYS2sOqTuMpoF3BR0-v4",
            tts_provider_ko=os.getenv("TTS_PROVIDER_KO") or "Amazon",
            voice_ko=os.getenv("VOICE_KO") or "Seoyeon-Neural",
            transcription_provider=os.getenv("TRANSCRIPTION_PROVIDER") or "Deepgram",
            stt_language=os.getenv("STT_LANGUAGE") or "multi",
            turn_detection=_bool("TURN_DETECTION", True),
            speech_timeout_ms=_int("SPEECH_TIMEOUT_MS", 1200),
            interrupt_sensitivity=os.getenv("INTERRUPT_SENSITIVITY") or "medium",
            echo_filter=_bool("ECHO_FILTER", True),
            dtmf=_bool("DTMF_DETECTION", True),
            greeting_interruptible=os.getenv("GREETING_INTERRUPTIBLE") or "any",
            hints=os.getenv("CR_HINTS", DEFAULT_HINTS) if os.getenv("CR_HINTS") is not None else DEFAULT_HINTS,
            reconnect=_bool("APPLICATION_RECONNECT", True),
            hold_minutes=_int("HOLD_MINUTES", 10),
            silence_nudge_s=float(os.getenv("SILENCE_NUDGE_S") or 7.0),
            silence_hangup_s=float(os.getenv("SILENCE_HANGUP_S") or 7.0),
            llm_phrase_timeout_ms=_int("LLM_PHRASE_TIMEOUT_MS", 2500),
            max_call_s=_int("MAX_CALL_SECONDS", 900),
            operator_number=os.getenv("OPERATOR_NUMBER", ""),
            operator_name=os.getenv("OPERATOR_NAME") or "the lot attendant",
            admin_token=os.getenv("ADMIN_TOKEN", ""),
            allow_outbound=_bool("ALLOW_OUTBOUND", True),
            data_path=Path(os.getenv("LOTS_PATH") or ROOT / "data" / "lots.json"),
            db_path=os.getenv("DB_PATH") or str(ROOT / "var" / "spotline.db"),
            demo_mode=_bool("DEMO_MODE", True),
        )

    # ------------------------------------------------------------------
    @property
    def llm_phrase_s(self) -> float:
        return self.llm_phrase_timeout_ms / 1000.0

    @property
    def ws_url(self) -> str:
        base = self.public_base_url
        if base.startswith("https://"):
            return "wss://" + base[len("https://"):] + "/ws"
        if base.startswith("http://"):
            return "ws://" + base[len("http://"):] + "/ws"
        return base + "/ws"

    @property
    def voice_url(self) -> str:
        return self.public_base_url + "/voice"

    @property
    def connect_action_url(self) -> str:
        return self.public_base_url + "/twilio/connect-action"

    @property
    def whisper_url(self) -> str:
        return self.public_base_url + "/twilio/whisper"

    def describe(self) -> dict:
        """Redacted settings for /healthz — never echoes secrets."""
        return {
            "public_base_url": self.public_base_url,
            "ws_url": self.ws_url,
            "signature_mode": self.signature_mode,
            "auth_token_set": bool(self.twilio_auth_token),
            "greeting_lang": self.greeting_lang,
            "voices": {"en-US": f"{self.tts_provider_en}/{self.voice_en}",
                       "ko-KR": f"{self.tts_provider_ko}/{self.voice_ko}"},
            "stt_language": self.stt_language,
            "turn_detection": self.turn_detection,
            "operator_set": bool(self.operator_number),
            "hold_minutes": self.hold_minutes,
            "demo_mode": self.demo_mode,
        }
