"""SQLite persistence: holds, caller memory and a transcript tail.

Two rules decide the shape of this file:

* A caller's number is never stored. What is stored is a salted hash, so "welcome
  back, your space at Hwaseo West is still held" works without this repository or
  its database becoming a phone book.
* Nothing here may take the call down. Every method is short, synchronous and
  guarded at the call site; SQLite in WAL mode handles the load of one hotline.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import time
from pathlib import Path

from .core.holds import HoldBook, HoldError, choose_code
from .core.models import Hold


class SqliteStore(HoldBook):
    def __init__(self, path: str | Path, pepper: str | None = None) -> None:
        self.path = str(path)
        self.pepper = (pepper or os.getenv("CALLER_HASH_PEPPER") or "spotline-demo-pepper").encode()
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._migrate()

    def _migrate(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS holds (
                code TEXT PRIMARY KEY,
                lot_id TEXT NOT NULL,
                lot_name TEXT NOT NULL,
                caller_key TEXT NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                minutes INTEGER NOT NULL,
                released INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS holds_lot ON holds(lot_id, expires_at);
            CREATE TABLE IF NOT EXISTS caller_memory (
                caller_key TEXT PRIMARY KEY,
                calls INTEGER NOT NULL DEFAULT 0,
                last_lot TEXT,
                last_seen REAL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                state TEXT NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS calls (
                call_sid TEXT PRIMARY KEY,
                started_at REAL,
                ended_at REAL,
                lang TEXT,
                outcome TEXT,
                turns INTEGER,
                first_audio_ms REAL
            );
            """
        )
        self._conn.commit()

    # -------------------------------------------------------------- caller key
    def caller_key(self, phone: str) -> str:
        if not phone:
            return "anonymous"
        return hmac.new(self.pepper, phone.encode(), hashlib.sha256).hexdigest()[:32]

    def note_call(self, caller_key: str, now: float | None = None) -> int:
        now = time.time() if now is None else now
        self._conn.execute(
            "INSERT INTO caller_memory(caller_key, calls, last_seen) VALUES(?,1,?) "
            "ON CONFLICT(caller_key) DO UPDATE SET calls=calls+1, last_seen=excluded.last_seen",
            (caller_key, now),
        )
        self._conn.commit()
        row = self._conn.execute("SELECT calls FROM caller_memory WHERE caller_key=?",
                                 (caller_key,)).fetchone()
        return int(row["calls"]) if row else 1

    def remember_lot(self, caller_key: str, lot_name: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self._conn.execute(
            "INSERT INTO caller_memory(caller_key, calls, last_lot, last_seen) VALUES(?,0,?,?) "
            "ON CONFLICT(caller_key) DO UPDATE SET last_lot=excluded.last_lot, "
            "last_seen=excluded.last_seen",
            (caller_key, lot_name, now),
        )
        self._conn.commit()

    def last_lot(self, caller_key: str) -> str | None:
        row = self._conn.execute("SELECT last_lot FROM caller_memory WHERE caller_key=?",
                                 (caller_key,)).fetchone()
        return row["last_lot"] if row else None

    # ------------------------------------------------------------------ holds
    def create(self, *, lot_id: str, lot_name: str, caller_key: str, minutes: int,
               available: int, now: float | None = None) -> Hold:
        now = time.time() if now is None else now
        active = self._conn.execute(
            "SELECT COUNT(*) AS n FROM holds WHERE lot_id=? AND expires_at>? AND released=0",
            (lot_id, now),
        ).fetchone()["n"]
        if available - int(active) <= 0:
            raise HoldError("no space left to hold")
        for _ in range(50):
            code = choose_code()
            try:
                self._conn.execute(
                    "INSERT INTO holds(code, lot_id, lot_name, caller_key, created_at,"
                    " expires_at, minutes) VALUES(?,?,?,?,?,?,?)",
                    (code, lot_id, lot_name, caller_key, now, now + minutes * 60, minutes),
                )
                self._conn.commit()
                return Hold(code=code, lot_id=lot_id, lot_name=lot_name,
                            caller_key=caller_key, created_at=now,
                            expires_at=now + minutes * 60, minutes=minutes)
            except sqlite3.IntegrityError:
                continue
        raise HoldError("could not allocate a code")

    def get(self, code: str, now: float | None = None) -> Hold | None:
        now = time.time() if now is None else now
        row = self._conn.execute(
            "SELECT * FROM holds WHERE code=? AND expires_at>? AND released=0",
            (str(code).strip(), now),
        ).fetchone()
        return _row_to_hold(row) if row else None

    def release(self, code: str) -> bool:
        cur = self._conn.execute("UPDATE holds SET released=1 WHERE code=? AND released=0",
                                 (str(code).strip(),))
        self._conn.commit()
        return cur.rowcount > 0

    def active_for_callers(self, caller_key: str, now: float | None = None) -> list[Hold]:
        now = time.time() if now is None else now
        rows = self._conn.execute(
            "SELECT * FROM holds WHERE caller_key=? AND expires_at>? AND released=0",
            (caller_key, now),
        ).fetchall()
        return [_row_to_hold(r) for r in rows]

    def sweep(self, now: float | None = None) -> int:
        """Drop holds that expired more than an hour ago; keep recent ones for audits."""
        now = time.time() if now is None else now
        cur = self._conn.execute("DELETE FROM holds WHERE expires_at < ? AND released=0 AND expires_at < ?",
                                 (now - 3600, now - 3600))
        self._conn.commit()
        return cur.rowcount

    # --------------------------------------------------------------- sessions
    def save_session(self, session_id: str, state: dict) -> None:
        self._conn.execute(
            "INSERT INTO sessions(session_id, state, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(session_id) DO UPDATE SET state=excluded.state, "
            "updated_at=excluded.updated_at",
            (session_id, json.dumps(state, ensure_ascii=False), time.time()),
        )
        self._conn.commit()

    def load_session(self, session_id: str) -> dict | None:
        row = self._conn.execute("SELECT state FROM sessions WHERE session_id=?",
                                 (session_id,)).fetchone()
        return json.loads(row["state"]) if row else None

    # ------------------------------------------------------------------ calls
    def close_call(self, call_sid: str, *, lang: str, outcome: str, turns: int,
                   first_audio_ms: float | None, started_at: float | None) -> None:
        self._conn.execute(
            "INSERT INTO calls(call_sid, started_at, ended_at, lang, outcome, turns,"
            " first_audio_ms) VALUES(?,?,?,?,?,?,?) ON CONFLICT(call_sid) DO UPDATE SET"
            " ended_at=excluded.ended_at, outcome=excluded.outcome, turns=excluded.turns",
            (call_sid, started_at or time.time(), time.time(), lang, outcome, turns,
             first_audio_ms),
        )
        self._conn.commit()

    def active_holds(self, now: float | None = None) -> list[dict]:
        now = time.time() if now is None else now
        rows = self._conn.execute(
            "SELECT code, lot_name, expires_at, minutes FROM holds WHERE expires_at>? "
            "AND released=0 ORDER BY expires_at", (now,)).fetchall()
        return [dict(r) for r in rows]


def _row_to_hold(row: sqlite3.Row) -> Hold:
    return Hold(code=row["code"], lot_id=row["lot_id"], lot_name=row["lot_name"],
                caller_key=row["caller_key"], created_at=row["created_at"],
                expires_at=row["expires_at"], minutes=row["minutes"])
