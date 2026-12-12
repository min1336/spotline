# Devpost submission — copy/paste fields

Everything below is submission-ready except the four bracketed placeholders, which can only be
filled once the number is live.

---

## Project name

**Spotline**

## Elevator pitch (155 characters max)

A parking hotline that answers in one ring, finds a space that actually fits the caller's car, and holds it with a gate code — English or Korean.

## Track

**Track 1: The Voice AI Agent** — an automated phone hotline that does real work and ends with
an action taken (a held space and a barrier code).

## Built with

Twilio Conversation Relay · Twilio Programmable Voice · Python 3.12 · FastAPI · WebSockets ·
Anthropic / OpenAI / Gemini (bring-your-own) · SQLite · ElevenLabs + Amazon Polly (via Twilio) ·
Deepgram multilingual STT (via Twilio) · Fly.io · pytest

## Links

* Code repository: `[https://github.com/<handle>/spotline]` (MIT, at the top of the repo)
* Video (public, under 3 minutes): `[https://youtu.be/<id>]`
* Phone number for judging: `[+1 ...]`
* Outbound trigger (optional): `POST https://<host>/trigger {"to":"+1..."}` with the
  `x-admin-token` header supplied in the testing instructions.

---

## Inspiration

In Suwon, where this was built, parking signs are optimistic: a lot advertises free space while
its barrier says full, and a rooftop lot with a 2.05 m ceiling will happily sell a ticket to an
SUV with a roof box. Drivers circle. Operators pay someone to answer a phone and read numbers
off a screen — a person doing, badly, exactly what a voice agent should do well.

I run a small parking-availability service, so the calls are not hypothetical: the questions
drivers actually ask are "where is there space right now", "will my car fit", "how much", and
"the barrier will not open". That last one is why most phone automation fails. It is not a
question, it is a problem, and it ends with a human on the other end of the line.

## What it does

Spotline answers a real phone call to a parking operator's number and does four things:

1. **Answers in one ring with live numbers.** The greeting is built at call time from the
   occupancy feed and spoken by Twilio before any AI is involved: *"Spotline. Six spaces at
   Hwaseo Station West right now. Where are you headed?"*
2. **Understands a driver, not a form.** *"Near Hwaseo, about two hours, I've got an SUV with a
   roof box"* is one breath. It extracts the area, the duration and the vehicle. The roof box
   matters: 2.1 m clears neither of the two nearest lots, so the agent does not say "no" — it
   offers Paldalmun Public Lot, eight minutes on foot, 800 won an hour, and says why.
3. **Holds a space and gives a code.** *"Done. Paldalmun Public Lot. Your code is three, one,
   four, nine — key that in at the barrier. It is yours for the next ten minutes."* The code is
   unique among live holds, counted against availability, and expires.
4. **Hands off like a person would.** *"The barrier won't open"* gets troubleshooting first,
   then a warm transfer: the on-site attendant's phone rings with a whisper — *"A driver at
   Paldalmun Public Lot needs help with barrier gate. Their hold code is three one four nine."*
   — before the driver is bridged, so nobody has to repeat themselves.

The same number answers in Korean, without a language menu: the caller speaks Korean and the
agent replies in Korean, with a Korean voice, in the same call.

## How I built it

Twilio Conversation Relay for the voice layer (STT, TTS, turn-taking, interruption, reconnects)
and a Python service for everything that is actually the product. The architecture follows one
rule: **the model writes the words, the code owns the numbers.**

* `spotline/core/` is a pure kernel — no web, no SDK, no network. Policy, ranking, holds, the
  fact guard, text normalisation. It runs identically in a test, in a terminal, and on a call.
* The language model does two bounded jobs: turn messy speech into slots (900 ms deadline) and
  re-say a sentence the policy already decided (2.5 s deadline). Both are optional.
* Before anything is spoken, the sentence is scanned: every number and lot name in it must exist
  in the fact packet that produced it. If not, the caller hears the template instead. That is
  how the agent can use a generative model on a phone line without ever inventing "nine spaces".
* Conversation Relay's own failure modes are handled explicitly: a silence timer (Twilio sends
  no message for a silent caller), echo filtering against self-interruption, `applicationReconnect`
  with SQLite-backed session state, and `relay.validate()` on every outbound message so an
  invalid field can never end a call with 64101.

Testing followed the same split. 206 tests, including an end-to-end pre-flight that starts a
real server, fetches the real TwiML, and drives three phone calls over a real WebSocket speaking
the exact Conversation Relay protocol — no Twilio account needed, so the whole chain is checked
on every commit.

## Challenges

**The five-second silence that looks like a crash.** Conversation Relay only sends a prompt
after the caller speaks. A caller who says nothing produces no message, no error, and no audio —
a dead line that looks like a bug in the demo. The fix is a timer in our process, started when
the agent stops speaking: 7 s → "Are you still there?" → 7 s → a polite goodbye and a clean
`end`. It is the single highest-value 20 lines in the repo.

**Making a generative model safe to put on a phone.** Prompt instructions ("do not invent
numbers") are a suggestion. The workable answer was structural: the policy decides the sentence
and its facts first, the model only rewrites it, and a set comparison decides whether the
rewrite may be spoken. Writing the guard found two real bugs in my own templates — a clock time
that parsed as the number 64, and a raw gate code that parsed as 4,821 — which is exactly the
class of error that would have reached a judge's ear.

**Speaking numbers a human can act on.** "4821" from a TTS engine is *four thousand eight
hundred twenty-one*; a gate keypad needs *four, eight, two, one*. Every number in this repo is
normalised for speech, in two languages, and the same normalisation feeds the guard so what was
checked is what is said.

**A model that is allowed to fail.** Anthropic, OpenAI and Gemini all go down; keys run out of
credit. Every model call has a deadline and a return value of `None`, and the templates are
good enough that `LLM_PROVIDER=none` is a complete product — plainer, but complete. On a hotline
that is not a fallback feature, it is the baseline.

## Accomplishments I am proud of

* A caller can interrupt mid-sentence, change their mind, press 1 or 2, go silent, or ask for a
  human — and the call survives all five.
* The agent widens a search instead of refusing: the roof-box case is the demo I would show
  first, because it is the moment the agent stops sounding like a script.
* The hold code in the transcript is provably a real hold — the pre-flight compares what was
  spoken against what is in the database.
* Korean and English on one number, detected from speech, with the right voice for each.

## What I learned

That the hard part of a voice agent is not the model. It is turn-taking, silence, interruption
and not lying — the four things a caller notices within ten seconds, and the four things a
prompt cannot fix.

## What's next

* Wire the `OccupancySource` interface to the real sensor feed (it is one class) and run it for
  the operator's actual lots.
* Extend the hold into the barrier: the code the agent speaks is already the code the controller
  would accept.
* A call-back list for full lots: the agent already has the caller's hashed key and the wait
  time; it can ring them when a space frees.
* Conversation Intelligence for post-call summaries to the operator (which lots ran full, what
  drivers complained about).

## Testing instructions

See `submission/TESTING.md`. Short version: call the number and say *"I'm near Hwaseo Station,
about two hours, SUV with a roof box"*, then *"yes please"*, then *"the barrier won't open"*.

---

## Notes for the submitter (delete before submitting)

* The repository must be **public** with the MIT licence visible in the About section — Devpost
  checks that the licence is detectable at the top of the repo page.
* The video must be **public on YouTube** and under 3 minutes; judges are not required to watch
  past 3:00. Live call in the first 10–15 seconds.
* The number must stay reachable, free of charge, through the end of judging (16 February 2027,
  17:00 PT) — see `RUNBOOK.ko.md` §8 for the exact uptime checks.
* If the number changes after submission, update the Devpost testing field *and* the video
  description; a judge who dials a dead number scores nothing else in the entry.
