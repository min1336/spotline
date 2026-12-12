# Demo video — 3:00, shot by shot

Rules that shape this script: **a live call working in the first 10–15 seconds**, under three
minutes total, public on YouTube, no third-party music. Judges are not required to watch past
3:00, so nothing important goes after 2:45.

Record the call audio from a phone on speaker into the same recording as the screen, or record
both tracks and align. Do not narrate over the caller — let the agent be heard.

---

## Before you record

- [ ] Deployed instance, `min_machines_running = 1`, called once from a phone ten minutes
      earlier so the container is warm.
- [ ] `LLM_PROVIDER` set and `python -m tools.llmcheck` passes.
- [ ] A second screen with `/metrics` open, refreshed after each call.
- [ ] Phone at full volume, in a quiet room, on a stand. Do not hold it — the handling noise
      cuts the first sentence.
- [ ] Terminal open at the repo with `python -m spotline.sim --script calls/gate-jam.txt`
      ready as a fallback if the PSTN audio misbehaves mid-take.
- [ ] Clock visible or a stopwatch running; the cut list below assumes exact seconds.

---

## The script

### 0:00 – 0:15 · Live call, first frame

**On screen:** the phone, dialling, the number visible. Agent audio starts at ~0:04.

> **AGENT:** "Spotline. Six spaces at Hwaseo Station West right now. Where are you headed?"
>
> **CALLER (you, in the car, hands-free):** "Uh, yeah — I'm near Hwaseo station, about two
> hours, and I've got the SUV with the roof box on."

**Say over the first two seconds only (voice-over, no music):** *"This is a real call to a real
number. The agent answers in one ring with live numbers — no menu."*

### 0:15 – 0:45 · The moment that is not a script

> **AGENT:** "Nothing in Hwaseo fits your car, but Paldalmun Public Lot does — eight minutes on
> foot, eight hundred won an hour. Want me to hold you a space for ten minutes? There is also
> City Hall Annex, six minutes away."
>
> **CALLER:** "Wait — actually make it three hours."
>
> **AGENT (interrupted mid-sentence, re-plans):** "…three hours, still Paldalmun, eight hundred
> won an hour. Want me to hold it?"

Cut hard on the interruption. Freeze frame for 1 s with the caption:

> **"She interrupted mid-sentence. It stopped talking and re-planned."**

### 0:45 – 1:05 · The action

> **CALLER:** "Yes please."
>
> **AGENT:** "Done. Paldalmun Public Lot. Your code is three, one, four, nine — key that in at
> the barrier. It is yours for the next ten minutes."

**On screen:** switch to `/holds` for one second — the code, the lot, the expiry. Caption:
*"The code she just heard is a hold that exists. Counted against capacity, unique, expiring."*

### 1:05 – 1:30 · The barrier

> **CALLER:** "The barrier won't open."
>
> **AGENT:** "Try the call button on the barrier first. If it still will not lift, I can put you
> straight through to the lot. Your code three, one, four, nine is still live."
>
> **CALLER:** "Yes, please."
>
> **AGENT:** "Putting you through to the attendant now — please stay on the line."

**On screen:** the attendant's phone ringing, whisper audio: *"Spotline transfer. A driver at
Paldalmun Public Lot needs help with barrier gate. Their hold code is three one four nine."*
Caption: *"Warm transfer: the attendant hears the context before the driver is bridged."*

### 1:30 – 1:50 · Same number, Korean

Cut to a second call. Korean audio with English subtitles burned in.

> **CALLER:** "화서역 근처에 두 시간 주차할 건데요."
> *(subtitle: "Near Hwaseo Station, two hours.")*
>
> **AGENT:** "Hwaseo Station West에 지금 십일 자리 있습니다. 걸어서 삼분, 한 시간에 천오백 원.
> 십분 동안 잡아드릴까요?"
> *(subtitle: "Eleven spaces at Hwaseo Station West right now. Three minutes on foot, 1,500 won
> an hour. Shall I hold one for ten minutes?")*
>
> **CALLER:** "네." *(subtitle: "Yes.")*

Caption: *"No language menu. Same number. It hears Korean and answers in Korean."*

### 1:50 – 2:20 · Why it cannot lie

Cut to the editor showing three things, fast, with a calm voice-over:

1. `spotline/core/policy.py` — the `Action` with its `facts` dict. *"The decision layer writes
   the sentence and the numbers that back it."*
2. `spotline/core/guard.py` — the set comparison, 20 lines visible. *"Before Twilio speaks a
   sentence, every number in it must already exist in that packet. If the model invents one,
   the caller hears the template instead."*
3. Run the hallucination test live:
   ```bash
   python -m pytest tests/test_session.py -k hallucinating -q
   ```
   *"This test is the whole promise: a model that says forty-two spaces gets replaced, and the
   metric records it."*

### 2:20 – 2:40 · Measured, not claimed

**On screen:** `/metrics` from the calls just made, plus the pre-flight output.

```bash
python -m tools.preflight
```

*"Every message this server sends is validated against Twilio's schema — an invalid field is an
error that ends a call. And the call you just heard is reproducible without a phone number:
this pre-flight starts a real server and makes three calls over a real WebSocket."*

Read two numbers aloud: the p95 first-token latency and the guard trips. Do not round them down.

### 2:40 – 3:00 · Close

**On screen:** the number, large. Then the repo URL.

> "Spotline. One number, two languages, ten-minute holds, and an attendant who already knows why
> you are calling. The code is MIT licensed — call it, it answers."

Stop at 2:55. Never let the video hit 3:00 exactly; players truncate.

---

## Alternate takes worth having

* **Silence:** call, say nothing for eight seconds → *"Are you still there?"* Two seconds of that
  in the video is enough to prove the line is alive.
* **Wrong number / nonsense:** *"Do you sell tyres?"* → it steers back to parking in one
  sentence. Shows restraint, and that the agent is not a chatbot with a phone number.
* **Keypad:** press `2` at the offer. Shows DTMF on the same path as speech.

## Thumbnail

The phone screen at 0:45, with the caption **"Your code is three, one, four, nine."** Text on
the image: *"It holds the space."* No stock photography of cars.

## Description to paste under the video

```
Spotline — a voice AI parking hotline. Twilio Voice AI Hackathon, Track 1.

Call: [NUMBER]
Code: [REPO URL] (MIT)

Twilio Conversation Relay handles the voice; a deterministic kernel decides what is true. Every
number the caller hears is checked against the fact packet that produced it before TTS speaks
it. English and Korean on one number, ten-minute holds with real gate codes, and a warm transfer
to the on-site attendant when the barrier will not lift.

The inventory in the demo is synthetic; no customer or operator data is used.
```
