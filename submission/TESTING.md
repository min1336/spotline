# Judge's guide — how to test Spotline

You do not need an account, a login or an app. Dial the number and talk.

**Number:** `[+1 ... ]` (the number on the submission form)

The line is live 24/7 through the end of judging (16 February 2027, 17:00 PT). If you reach a
voicemail or a carrier error, the deployment is down, not the project — the recording in the
video is the same code path, and `python -m tools.preflight` reproduces it locally in ten
seconds with no Twilio account (see *"Test it without a phone"* below).

---

## Three calls worth making

### 1. The one in the video (about 60 seconds)

| You say | Expect |
|---|---|
| *"I'm near Hwaseo Station, about two hours, I have an SUV with a roof box."* | It names a lot that clears a 2.1 m roof, the walk time and the hourly price, and offers to hold a space. Hwaseo's own lots are too low, so it should say so and send you eight minutes down the road. |
| *"Yes please."* | A four-digit code, read digit by digit, with the lot name and a ten-minute expiry. |
| *"The barrier won't open."* | Two sentences of troubleshooting, then an offer to transfer to the attendant. |
| *"Yes."* | It transfers. The attendant hears the lot and the code before being connected to you. |

### 2. Interrupt it

At any point while it is speaking, start talking. It should stop within a syllable or two and
answer what you actually said — try *"wait, make it three hours"* in the middle of the offer.
Then try pressing **1** or **2** on the keypad while it lists two options.

### 3. Say nothing

After the greeting, wait. At about seven seconds: *"Are you still there?"* Seven seconds later it
says goodbye and hangs up cleanly. A line that goes silent forever is the failure mode this
guards against.

### Bonus: Korean

Speak Korean on the same number — *"화서역 근처에 두 시간 주차할 건데요"*. There is no language
menu; it detects Korean from your speech and replies in Korean with a Korean voice.

---

## What it will not do

* **It does not take payment** and does not sell anything. It holds a space and reads a code.
* **It is not a general assistant.** Ask about the weather and it steers back to parking. That
  is deliberate: the caller is driving.
* **The inventory is synthetic.** Seven fictional lots named after real Suwon districts. No real
  customer, operator or vehicle data is stored or served — see `data/lots.json`, first field.
* **A hold is real inside the system** (counted against capacity, unique code, expiring) but the
  barrier in the demo is not wired to it.
* **Calls are not recorded by default** and caller numbers are stored only as a salted hash.

---

## Test it without a phone

```bash
pip install -r requirements.txt
python -m tools.preflight      # real server, real WebSocket, three scripted calls, prints PASS
python -m pytest -q            # 206 tests, ~5 seconds
python -m spotline.sim --script calls/gate-jam.txt     # type or script your own call
```

`tools/preflight` prints every message exchanged with the exact Conversation Relay protocol and
fails if any of them would be rejected by Twilio, if a reply is slower than three seconds, or if
a spoken hold code is not a real hold in the database.

---

## Outbound trigger (optional)

If you would rather have it call you, the deployment exposes a rate-limited trigger:

```bash
curl -X POST https://[host]/trigger \
  -H "x-admin-token: [token on the submission form]" \
  -H "content-type: application/json" \
  -d '{"to":"+1XXXXXXXXXX"}'
```

US, Canadian and Korean numbers only; three calls per hour per IP. The same conversation runs —
the only difference is who dialled.

---

## If something is wrong

`https://[host]/healthz` returns the live configuration (secrets redacted), whether the TwiML
this server would emit passes its own linter, the model provider in use, and the current call
metrics. `https://[host]/metrics` returns latency percentiles, interrupt count, guard trips,
holds created and transfers. Both are unauthenticated on purpose: they are how you check the
claims in the write-up without taking my word for it.
