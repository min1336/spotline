# Spotline — the parking hotline that never puts you on hold

**A voice agent that answers a real phone call, finds a space that fits the caller's car, and
holds it with a gate code — in English or Korean, on the same number.**

Twilio Voice AI Hackathon · **Track 1: The Voice AI Agent** · MIT licensed

> Call **`+1 (202) 555-0100`** *(replace with your Twilio number before submitting — see
> `submission/TESTING.md`)*. Say: **"I'm near Hwaseo Station, about two hours, I have an SUV
> with a roof box."**

---

## The 30-second version

Drivers in a Korean city circle the block because the parking sign lies: full lots advertise
space, empty ones have a 2.0 m ceiling a roof box will not clear. Operators pay an attendant
to answer the phone and read numbers off a screen.

Spotline is that attendant, and it is faster, because it is not a chatbot with a phone number
bolted on:

| | |
|---|---|
| **It answers in one ring** | The welcome greeting is built at call time from live occupancy — Twilio speaks it before any WebSocket connects. |
| **It does not guess** | Every number the caller hears is checked against a fact packet before TTS sees it. If a model invents "nine spaces", the sentence is replaced, not spoken. |
| **It holds a real space** | Ten-minute hold, unique four-digit code, counted against availability, spoken digit by digit. |
| **It widens instead of refusing** | Nothing in Hwaseo clears a 2.1 m roof? It offers Paldalmun, eight minutes away, and says why. |
| **It hands off with context** | Barrier will not lift → warm transfer to the attendant, who hears the lot and the hold code *before* the driver is bridged. |
| **It survives its own model** | Provider timeout at 900 ms → deterministic parser. Phrasing timeout at 2.5 s → template. The call never dies because a vendor did. |
| **It remembers, without keeping your number** | Returning callers are greeted with their live hold, keyed by a salted hash — the database never holds a phone number. |

---

## A call, end to end

```
CALLER  I'm near Hwaseo station for about two hours, SUV with a roof box
AGENT   Nothing in Hwaseo fits your car, but Paldalmun Public Lot does — eight minutes
        on foot, eight hundred won an hour. Want me to hold you a space for ten minutes?
        There is also City Hall Annex, six minutes away.
CALLER  yes please
AGENT   Done. Paldalmun Public Lot. Your code is three, one, four, nine — key that in at
        the barrier. It is yours for the next ten minutes.
CALLER  the barrier won't open
AGENT   Try the call button on the barrier first. If it still will not lift, I can put you
        straight through to the lot. Your code three, one, four, nine is still live.
CALLER  yes
AGENT   Putting you through to the attendant now — please stay on the line.
        → warm transfer; the attendant hears "A driver at Paldalmun Public Lot needs help
          with barrier gate. Their hold code is three one four nine." before being bridged.
```

The same number, same call, in Korean (no "press 2 for Korean"):

```
CALLER  화서역 근처에 두 시간 주차할 건데요
AGENT   Hwaseo Station West에 지금 십일 자리 있습니다. 걸어서 삼분, 한 시간에 천오백 원.
        십분 동안 잡아드릴까요?
```

---

## How it is built

![Architecture: the model writes the words, the code owns the numbers](docs/architecture.png)

```
                PSTN                                     your process
  ┌──────────┐   INVITE   ┌──────────────┐  TwiML   ┌──────────────────────────────────┐
  │  Caller  │───────────►│    Twilio    │─────────►│ POST /voice                      │
  │  phone   │            │    Voice     │          │   greeting built from live feed  │
  └──────────┘            │              │          │   <Connect><ConversationRelay>   │
       ▲                  │ Conversation │◄─────────┼── WebSocket /ws (wss)            │
       │  audio           │    Relay     │  JSON    │      ├─ session.py  turn-taking  │
       └──────────────────│  STT + TTS   │◄────────►│      │   silence, barge-in, abort │
                          └──────────────┘  tokens  │      ├─ core/policy.py  decisions │
                                 │                  │      ├─ core/lots.py    facts     │
                                 │  hand off        │      ├─ core/guard.py   promise   │
                                 ▼                  │      └─ brain.py        wording   │
                          POST /twilio/connect-action│                                  │
                          <Dial><Number url=whisper>└──────────────────────────────────┘
                                 │
                          on-site attendant
```

* **Twilio handles the voice**: Deepgram STT (multilingual), ElevenLabs v4 and Amazon Polly
  TTS, turn detection, echo filtering, barge-in, reconnects. No audio code in this repo.
* **This repo handles the work**: what to say, which space, whether it is true.
* **The kernel is deterministic** (`spotline/core/`): no web framework, no SDK, no network.
  It can be replayed, unit-tested and argued with. 217 tests run in five seconds.

Two design decisions that are not defaults, and why:

1. **Replies are composed before they are spoken.** Streaming the first sentence saves
   ~400 ms but risks a talk cycle that never receives its final token when a provider stalls;
   on a phone line that is an agent that does not know it stopped talking. The reply budget is
   2.5 s, the template is already in hand, and the real numbers are on `/metrics`.
2. **The model never owns a number.** It rewrites a decided sentence in better words; a set
   comparison against the fact packet decides whether the caller may hear it. When the guard
   trips, the caller hears the template — which is why the template has to be good enough to
   be the whole product when there is no model at all (`LLM_PROVIDER=none`).

---

## Run it

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # optional: LLM_PROVIDER=none runs on templates alone

# 1. the whole chain, end to end, with no Twilio account:
python -m tools.preflight     # starts a real server, fetches the TwiML, makes three calls
python -m pytest -q           # 217 tests

# 2. talk to it yourself, in a terminal:
uvicorn spotline.main:app --port 8000 &
python -m spotline.sim --script calls/gate-jam.txt
python -m spotline.sim --lang ko-KR --script calls/korean.txt
```

`python -m spotline.sim` speaks the real Conversation Relay protocol — the same `setup`,
`prompt` and `last` semantics Twilio uses — so a rehearsal in a terminal is the same code path
a judge exercises on the phone.

### Put it on a phone number

```bash
fly launch --no-deploy --name spotline          # then edit fly.toml (auto_stop_machines = false)
fly secrets set TWILIO_AUTH_TOKEN=... PUBLIC_BASE_URL=https://spotline.fly.dev \
                GEMINI_API_KEY=... ADMIN_TOKEN=... CALLER_HASH_PEPPER=...
fly deploy
```

Then in the Twilio console: accept the **Predictive and Generative AI/ML Features Addendum**,
point your number's *A call comes in* at `https://<host>/voice`, buy a local number, and call
it. Full click-by-click instructions — including the $25 promo code and why a trial account
cannot use Conversation Relay — are in **`RUNBOOK.ko.md`** (Korean) and
**`submission/TESTING.md`** (English, judge-facing).

---

## What is measured, and what is not

Everything below is printed by `python -m tools.preflight` on this repository, over a real
socket, with the model disabled (template path). Run it yourself.

| Claim | Where it comes from |
|---|---|
| 217 tests, ~5 s | `pytest -q` |
| Every outbound message validates against Twilio's schema (`64101`/`64107` cannot happen) | `spotline/relay.py` + `tests/test_relay.py` + preflight |
| TwiML lints clean for every response this server can emit, including failure paths | `spotline/twiml.py` + `tests/test_twiml.py` |
| A spoken hold code always exists in the store | `tools/preflight.py` (compares the transcript with `store.active_holds()`) |
| Ground-truth-free fact checking: the model cannot introduce a number | `tests/test_session.py::test_hallucinating_model_is_replaced_by_the_template` |
| A model that is configured but refusing does not break the call | run with `LLM_PROVIDER=anthropic` and a key with no balance: two-turn call completed, `errors={}`, 370–520 ms added per turn |

**Not measured here, stated plainly:** latency with a live model and latency on real PSTN
audio. The loopback numbers are ~1–5 ms because they exclude the provider and the carrier.
`/metrics` reports the real distribution on a deployed instance: `first_token_ms` p50/p95,
interrupt rate, guard trips, holds, transfers. The demo video shows it after real calls.

---

## Repository map

```
spotline/
  main.py         HTTP: /voice TwiML, /ws relay, /twilio/connect-action, /healthz, /metrics
  session.py      one call: turn-taking, barge-in, silence, deadlines, abort
  relay.py        outbound protocol, validated before it hits the socket
  twiml.py        TwiML + a linter that knows Twilio's attribute set
  brain.py        Anthropic / OpenAI / Gemini / none, with hard deadlines
  config.py       environment, with defaults safe on a live line
  store.py        SQLite: holds, hashed caller memory, session snapshots
  sim.py          a caller you can type for
  core/
    policy.py     what to do next, and the sentence that says it
    lots.py       inventory, synthetic occupancy feed, ranking, widening
    guard.py      the fact guard: numbers are checked, not trusted
    nlu.py        deterministic understanding (English + Korean)
    speak.py      numbers as words, codes as digits, times as speech
    holds.py      unique codes, expiry, capacity
tests/            217 tests, including an end-to-end pre-flight
tools/preflight.py  start a server, make three calls, prove it
tools/llmcheck.py   is the model reachable, and if not, exactly why
calls/            sample conversations for the simulator
docs/             architecture diagram (generated)
submission/       Devpost text, demo script, judge testing guide
DECISION.ko.md    why this track, why this idea (Korean)
RUNBOOK.ko.md     Korean, click-by-click
REVIEW-redteam.md the review that found the bugs this repo now fixes
```

---

## Honest boundaries

* **The inventory is synthetic.** Seven fictional lots in real Suwon districts. No customer,
  operator or vehicle data from any real parking business is in this repository, and the
  feed interface (`SyntheticFeed.observe`) is the seam where real sensor data plugs in.
* **It parks nobody.** It holds a space in its own database and reads a code; the barrier in
  the demo is spoken, not wired. The hold is the unit of work, and it is real: capacity is
  counted, codes are unique, and they expire.
* **One number, two languages, no menu.** Korean is detected from the caller's speech, so a
  judge in English never meets a language prompt.
* **Not a general assistant.** Ask it about the weather and it will get you back to parking.
  That restraint is the product: callers are driving.

MIT licensed. The design, the review and the failures are in `ARCHITECTURE.md` and
`REVIEW-redteam.md`.
