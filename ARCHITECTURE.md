# Architecture

How a call moves through this system, what each layer is allowed to decide, and what happens
when each part fails. Written so a judge can check the claims against the code.

---

## 1. The constraints that shaped it

Read off Twilio's documentation and the hackathon rules, not assumed:

| Fact | Consequence in this design |
|---|---|
| Conversation Relay sends `prompt` only **after the caller speaks**; a silent caller produces no message | A silence timer runs in our process, started when the agent *finishes* speaking (`session._arm_silence`) |
| `reportInputDuringAgentSpeech` defaults to `none` | We do not rely on receiving speech while talking; `interrupt` aborts the reply and wait for the next prompt |
| `interruptible` / `preemptible` must be **booleans**; anything else is error 64101, which **ends the call** | Every message goes through `relay.validate` before it is written |
| Unknown fields are error 64107; ten consecutive bad messages close the socket | Same validation, plus a schema with no free-form dicts |
| `applicationReconnect=true` replays buffered events after a drop, keyed by `sessionId` | Session state is snapshotted to SQLite after every turn; a reconnect restores it |
| Echo of the agent's own voice can be transcribed as the caller | `echoPromptFiltering=true` and `ignoreBackchannel=true` in TwiML |
| Conversation Relay is **not available on trial accounts** | The runbook upgrades before the number is bought; the server also runs with no Twilio at all (simulator + pre-flight) |
| TTS providers differ per language | `<Language code="ko-KR">` declares an Amazon Polly voice; English uses ElevenLabs v4 |

---

## 2. One turn, message by message

```
Twilio → {"type":"setup","sessionId":"VX…","callSid":"CA…","from":"+82…","customParameters":{…}}
       ← nothing. The greeting was already spoken from TwiML, before the socket existed.

Twilio → {"type":"prompt","voicePrompt":"near Hwaseo, two hours, SUV","lang":"en-US","last":true}
                                                                              │
   session._turn_task ─────────────────────────────────────────────────────┬─┘
     1. nlu.parse(text)                        deterministic slots, ~0.1 ms
     2. brain.understand(text, state)          LLM, deadline 900 ms, may return None
     3. merge_parsed(local, extra)             local wins on code / yes-no / duration
     4. policy.respond(state, parsed)          → Action(kind, say, facts, extra_ints, names)
     5. brain.phrase(action, …)                LLM, deadline 2500 ms, may return None
     6. guard.check(sentence, facts, …)        numbers and lot names must already exist
     7. speak.for_tts + split_for_streaming    words, not digits; sentences, not fragments
     8. relay.{text×n, end?}                   validated, then written
                                                                              │
       → {"type":"text","token":"Nothing in Hwaseo fits your car, …","last":false,"lang":"en-US"}
       → {"type":"text","token":"… Want me to hold you a space for ten minutes?","last":true,…}
```

The `Action` in step 4 is the whole contract between deciding and speaking:

```python
Action(kind="hold",
       say="Done. Paldalmun Public Lot. Your code is three, one, four, nine — …",
       facts={"lot_name": "Paldalmun Public Lot", "hold_code": "3149",
              "walk_minutes": 8, "price_krw_per_hour": 800, "hold_minutes": 10, …},
       extra_ints=(3, 1, 4, 9),        # the digits, allowed because we are reading them
       names=("Paldalmun Public Lot",))
```

`say` is already correct. The model may replace it; the guard decides whether the replacement
is allowed to be heard.

---

## 3. The fact guard

The model is shown a fact packet and asked to re-say a sentence. It is not trusted to keep the
numbers, so every candidate reply is scanned:

```
reply  "There are forty-two spaces at Seorak Tower, two minutes away."
ints_in(reply)      = {40, 2}          ← word numbers are parsed, not just digits
allowed_ints(facts) = {0, 2, 3, 4, 7, 8, 10, 12, 24, 50, 800, 1500, …}
names               = {"Hwaseo Station West"}
verdict             = TRIPPED (40; "Seorak Tower")
outcome             = the caller hears the template, and /metrics records guard_trip
```

Three details that took work:

* **`ints_in` reads words, not only digits** — "fifteen hundred", "one thousand five hundred"
  and "1,500" all resolve to 1500, in English and Korean. A guard that only greps `\d` is
  theatre.
* **Digits spoken with commas are separate numbers.** "six, three, zero, five" is `{6,3,0,5}`,
  never 6305 and never 14. This is why hold codes are spoken, not printed.
* **The guard caught two real template bugs during development** — a clock time rendered as
  "twelve fifty two" (parsed as 64) and a raw four-digit code inside a template (parsed as
  4,821). Both are now impossible, and `test_policy.py::test_every_template_survives_its_own_guard`
  sweeps every path in both languages so the next one is caught by CI, not by a judge.

---

## 4. What the policy decides

```
                 ┌────────── parse ──────────┐
 first prompt →  │ where?  minutes?          │ ── missing ──► ask (one question)
                 └───────────┬───────────────┘
                             │ both present
                             ▼
                    rank(query, now) ── nothing fits in the area ──► widen, say why
                             │
                             ▼
                     offer top two  ── "yes" / "the second one" / DTMF 1|2
                             │
                             ▼
              holds.create(…, available=free)  ── full ──► re-rank, offer again
                             │
                             ▼
                 hold: code + expiry (spoken)  ── "the gate won't open"
                             │                          │
                    "my code is 3149"                 ▼
                             │                 troubleshoot → "yes" → transfer
                             ▼
                     hold_again / hold_missing
```

Rules live in one function (`Policy.respond`), which is why the same call gives the same answer
twice and why a judge who calls back gets the same numbers.

Every `Offer` carries the numbers it is allowed to speak:

```python
{"lot_name": "Paldalmun Public Lot", "walk_minutes": 8, "price_krw_per_hour": 800,
 "free_spaces": 10, "clearance_m": 2.4, "hold_minutes": 10,
 "data_age_seconds": 43, "data_is_live": True, "outside_area": False}
```

Stale data is a first-class state: a sensor that stops reporting is ranked *lower* and the
agent says the age out loud ("the count for Paldalmun is 43 seconds old") instead of pretending.

---

## 5. Latency budget

| Stage | Budget | Measured (template path) | Notes |
|---|---|---|---|
| Twilio answers → greeting | 0 ms of ours | 0 | `welcomeGreeting` is in the TwiML, built at `/voice` |
| STT finalises the turn | 300–1200 ms | Twilio's | `turnDetection=true`, `speechTimeout=1200` |
| `nlu.parse` | < 1 ms | 0.1 ms | pure Python |
| `brain.understand` | 900 ms hard | 0 (skipped when `LLM_PROVIDER=none`) | returns `None` on timeout and the local parse stands |
| `policy.respond` | < 5 ms | 1–2 ms | pure functions |
| `brain.phrase` | 2500 ms hard | 0 | on timeout the template is used |
| guard + normalise + chunk | < 1 ms | < 1 ms | set comparison |
| Write tokens | < 1 ms | 1–5 ms loopback | |
| TTS first audio | ~100 ms (ElevenLabs v4) | Twilio's | |

The honest summary: **with no model the agent answers in single-digit milliseconds and sounds
like a script. With a model it sounds human and costs one provider round trip.** The design
exists so the first number never depends on the second.

---

## 6. Failure matrix

| Failure | What the caller experiences | Where it is handled |
|---|---|---|
| WebSocket never connects (64102) | `<Connect action>` fires → "Thanks for calling Spotline. Have a safe drive." | `main.connect_action` fallback |
| WebSocket drops mid-call | Conversation Relay reconnects (`applicationReconnect`), state restored from `sessions` table | `session._load` / `store.load_session` |
| Model returns nothing | Template, same facts | `session._speak_action` |
| Model invents a number | Template + `guard_trip` metric | `core/guard.py` |
| Model call raises | Caught per stage; the call continues | `session._turn_task` |
| Caller interrupts | In-flight reply aborted by generation counter | `session._on_interrupt`, `Aborted` |
| Caller goes quiet | 7 s → "Are you still there?" → 7 s → goodbye + `end` | `session._silence_loop` |
| Caller presses a key during an offer | Treated as a choice (1 = first, 2 = second) | `session._on_dtmf` |
| Barrier will not open | Warm transfer with the code whispered first | `twiml.handoff_response` |
| Twilio sends an unknown message type | Logged, ignored, never fatal | `session.feed` |
| Our own message would be invalid | Raised in tests; at runtime `validate` runs before `send` | `relay.validate` |
| No operator number configured | Transfer degrades to a sentence, not a dead air pocket | `twiml.handoff_response` |
| Database write fails | Metric recorded, call continues | `session._persist` |

---

## 7. Why Conversation Relay, not Agent Connect or Media Streams

* **Agent Connect** (Twilio's recommendation) is for agents that already live on AWS, Google,
  Azure or OpenAI. Ours does not: the decision layer is the point, it is 1,000 lines of Python
  with no vendor framework, and it must run in a single small container with a SQLite file.
* **Media Streams** would mean owning STT, TTS, end-pointing, echo cancellation and barge-in.
  That is a month of work and every one of those is a way to fail a live call. Twilio already
  does them well.
* **Conversation Relay** gives text in, text out, with Twilio's turn detection, interruption
  handling and reconnect semantics — and it is named first in the judging criteria for
  Technological Implementation.

The one thing this choice costs us: no sub-second *first syllable*. That is traded for a
protocol we can validate exhaustively (see `tests/test_relay.py`) and a fact guard we can
enforce on whole sentences.

---

## 8. Privacy

* **Caller numbers are never stored.** `store.caller_key()` is HMAC-SHA256 over the number with
  a deployment pepper; the database holds 32 hex characters. Returning-caller memory works
  because the same number hashes to the same key.
* **Transcripts are not persisted.** Only the last six turns live in memory, for phrasing
  context, and they die with the call. `/holds` exposes codes, lot names and expiry — never a
  caller.
* **The inventory is synthetic.** `data/lots.json` contains seven fictional lots. The
  `_note` field says so in the file a reader will open first.
* **The outbound trigger is closed by default** (`ADMIN_TOKEN` required, country allow-list,
  three calls per IP per hour). An open "we'll call you" form is a toll-fraud door.
