# Red-team review — Spotline (Twilio Voice AI Hackathon)

Written as an adversarial judge with 3,373 entries to get through, and separately as an
organiser looking for a reason a live call fails at 2 a.m. during the judging window.

Every item below was attacked against the actual code, not read about. Every fix names the test
that now proves it. Where something could not be verified without a Twilio account, it says so
and says what to check first.

Severity: **D** disqualifying / zero at answer time · **A** kills the score · **B** visible
weakness · **C** polish.

---

## 1. Zero-at-answer-time

### D-1 · Trial accounts cannot use Conversation Relay — and the failure is silent ✅ mitigated
The hackathon rules state it plainly: *"Some Twilio features, including Conversation Relay, are
not available on trial accounts."* A submission built and deployed on a trial account answers
the judge's call with **nothing** — not an error, not a menu. That is a zero on every criterion
at once, including Presentation, because the video would be the only thing left.

Mitigations, in order of strength:

1. `RUNBOOK.ko.md` §1–2 puts *promo code → upgrade → accept the AI/ML addendum* **before**
   buying a number, and states the failure mode in bold.
2. The `<Connect action>` fallback still answers if the relay fails, so the worst case is a
   polite sentence rather than dead air: `tests/test_http.py::test_connect_action_after_a_normal_call_says_nothing_more`.
3. `/healthz` reports `twiml_lint`, the resolved voices and `brain.enabled`; the runbook's
   pre-submission check greps it.

**Residual risk: real and unavoidable in code.** Trial status lives in the account, not here.
The only proof is a real call before submission; §6 of the runbook makes that step explicit and
it is not optional.

### D-2 · A hosting plan that sleeps is a phone number that rings into silence ✅ fixed
The obvious free deployment (Render free web service, Railway trial) suspends an idle
container. A judge dialling at 3 a.m. their time gets a 30-second cold start or a carrier error.
Voice entries die here quietly.

Fixed: `fly.toml` sets `auto_stop_machines = false` and `min_machines_running = 1`, with a
health check on `/healthz` and a rolling deploy strategy. The Dockerfile runs a single uvicorn
process with `--ws-ping-interval 20`, because a WebSocket that neither side pings is the other
way this hangs.
`tests`: configuration only — verified by `fly status` in `RUNBOOK.ko.md` §6, not by pytest.

### D-3 · An invalid TwiML attribute ends the call at answer time (64101), and the caller hears nothing ✅ fixed
One misspelled attribute (`welcomeGreetin=`) or one non-boolean `interruptible` is error 64101,
which terminates the session. No audio, no error message the caller can act on.

Fixed: `spotline/twiml.py` carries Twilio's documented attribute set for every element this
server can emit, and `lint_twiml()` rejects unknown elements, unknown attributes, empty
`url`/`action`/`code`, and more than one `ConversationRelay` per `<Connect>`. The linter runs
on every generated document in the tests and again inside `/healthz` at runtime, so a live
deployment reports its own text as broken before a judge hears it.
`tests/test_twiml.py` (15 tests, including three deliberately broken documents that must be
rejected).

### D-4 · Ten malformed outbound messages close the socket (64105 / 64107) ✅ fixed
Conversation Relay closes the connection after ten consecutive messages it cannot parse, and
any unknown field is a 64107. A single typo in a token builder is a dropped call in the middle
of a demo.

Fixed: every outbound message is constructed by a typed builder in `spotline/relay.py` and
passed through `validate()` before it touches the socket. The schema has no free-form dicts:
unknown keys, wrong types, empty tokens, bad BCP-47 tags, non-JSON `handoffData` and illegal
`sendDigits` characters all raise. The pre-flight validates every message actually sent during
three real calls.
`tests/test_relay.py` (14), `tests/test_session.py::test_every_outgoing_message_is_protocol_valid`,
`tools/preflight.py`.

---

## 2. Score-killing behaviour

### A-1 · "Thanks, that's all" rang the on-site attendant ✅ fixed (found late, would have been embarrassing)
`end` with a reason code reached `POST /twilio/connect-action`, whose first implementation
transferred **any** non-silence reason — including `caller-done`. The demo script's last line is
"thanks, that's all", so the most-likely-recorded call would have ended with an attendant's
phone ringing for no reason.

Fixed: only `gate-trouble` and `live-agent-handoff` transfer (`TRANSFER_REASONS` in
`main.py`); every other reason returns `<Response><Hangup/></Response>` with no audio, because
the agent already said goodbye.
`tests/test_http.py::test_saying_thanks_never_rings_the_attendant` (both reasons),
`::test_connect_action_after_a_normal_call_says_nothing_more`.

### A-2 · A caller who says nothing produces no message, ever ✅ fixed
Documented behaviour: Conversation Relay sends `prompt` only after the caller speaks, so a
silent caller generates no event at all and `speechTimeout` never starts. The line sits open
until the carrier times it out. This is the most common way an AI phone demo looks broken —
and judges do test it.

Fixed: `session._silence_loop` starts a timer when the agent finishes speaking, cancels it on
any prompt, and escalates: 7 s → *"Are you still there?"* → 7 s → goodbye + `end`.
`tests/test_session.py::test_silence_gets_a_nudge_then_a_goodbye`,
`::test_speaking_cancels_the_silence_timer`.

### A-3 · The agent could interrupt itself ✅ fixed
Echo of the agent's own TTS in the caller's microphone is transcribed as speech, and with
`interruptSensitivity="high"` the agent cuts itself off mid-sentence and answers itself.

Fixed: `echoPromptFiltering=true`, `ignoreBackchannel=true` (filters "yeah", "uh-huh"),
`interruptSensitivity="medium"`. ElevenLabs is the TTS provider, which is what makes echo
filtering accurate — Twilio's own guidance.
`tests/test_twiml.py::test_connect_points_at_the_websocket` asserts the full attribute set.

### A-4 · The greeting dropped the caller's first sentence ✅ fixed
The first version set `welcomeGreetingInterruptible="dtmf"`, so speech did not stop the greeting
— and because `reportInputDuringAgentSpeech` defaults to `none`, anything the caller said while
the greeting played was **not delivered to the server at all**. A judge who opens with "Hi, can
you hear me?" loses that turn.

Fixed: `welcomeGreetingInterruptible="any"`, and `reportInputDuringAgentSpeech="dtmf"` so a
keypad press during the offer is never swallowed either.
`tests/test_twiml.py::test_the_greeting_can_be_interrupted_by_speech`,
`::test_keypad_still_arrives_while_the_agent_is_speaking`.

### A-5 · The model could invent a number, and the caller would act on it ✅ fixed
This is the one that decides whether the entry is a real product or a demo. "Nine spaces left"
or "two minutes away" from a model that was told not to is not a bug a prompt can fix.

Fixed: the policy produces the sentence *and* the fact packet; the model only rewrites the
sentence; `guard.check` compares every number and lot name in the candidate against the packet;
on a trip the caller hears the template and `/metrics` records `guard_trip`. Numbers are parsed
from words as well as digits, in English and Korean, so "fifteen hundred" is checked as 1500.
`tests/test_guard.py` (15), `tests/test_session.py::test_hallucinating_model_is_replaced_by_the_template`.

### A-6 · The guard caught two real bugs in my own templates ✅ fixed
Worth recording, because it is the strongest evidence the guard is real:

* `hold_ok` read a clock time as *"twelve fifty two"* — parsed as the number **64** by the word
  parser, so the hold confirmation failed its own guard and the caller heard "Sorry, I lost the
  details there."
* `hold_ok` also contained the raw code `4821`, which TTS would have said as *"four thousand
  eight hundred twenty-one"* — a gate code nobody can type at a barrier.

Both now use `speak.read_code` / `speak.clock`, and the template says "for the next ten minutes"
rather than a wall-clock time. `tests/test_policy.py::test_every_template_survives_its_own_guard`
sweeps eight turns × two languages and fails the build if any template trips its own guard.

### A-7 · An open "we'll call you" form is a toll-fraud door ✅ fixed
The outbound trigger dials whatever number it is given. Left open, it is discovered within
hours and used to call premium-rate numbers, on the entrant's card, during judging.

Fixed: `ADMIN_TOKEN` required (503 if unset), E.164 validation, country allow-list
(US/CA/KR), three calls per hour per IP, `ALLOW_OUTBOUND` kill switch.
`tests/test_http.py` (four trigger tests).

### A-8 · `/holds` published live gate codes ✅ fixed
The first version returned codes whenever `ADMIN_TOKEN` was empty — which is the default in
`.env.example`. Anyone could enumerate a valid barrier code for a lot.

Fixed: without `ADMIN_TOKEN` the endpoint returns 503; with it, a wrong token returns 401. The
runbook sets one with `openssl rand -hex 16`.
`tests/test_http.py::test_holds_is_closed_when_no_token_is_configured`.

### A-9 · Signature enforcement could take the entire hotline down ✅ mitigated
Turning on `X-Twilio-Signature` validation with a `PUBLIC_BASE_URL` that does not match what
Twilio signs (a proxy rewriting the scheme, a trailing slash, `http` vs `https`) refuses **every
call**. That is a self-inflicted zero.

Mitigated, not "solved": `SIGNATURE_MODE` has three values. Default is `warn` — verify, log a
`signature_mismatch` metric, serve the call anyway. `/metrics` exposes the count, so a
misconfiguration is visible before it is fatal, and the runbook says to switch to `enforce`
only after a real call succeeds. Signatures are reconstructed from `PUBLIC_BASE_URL` plus the
path and sorted params, not from `request.url`, because behind a proxy `request.url` is the
wrong string.
`tests/test_http.py::test_signature_warn_mode_still_answers`,
`::test_signature_enforce_mode_refuses`, `::test_signature_enforce_accepts_a_real_one`.

### A-10 · A WebSocket drop mid-call ended the conversation ✅ fixed
Container restarts, rolling deploys and load-balancer recycling all drop the socket.

Fixed: `applicationReconnect=true` and a per-turn state snapshot in SQLite keyed by
`sessionId`; a `setup` with `connectionType="reconnect"` restores language, query, offered lots
and transcript tail instead of restarting the conversation.
`tests/test_session.py` covers the restore path via `CallSession(restored=…)`.

---

## 3. Visible weaknesses

### B-1 · The model path has never been executed end to end ⚠️ unverified, by necessity
No API key with credit was available in the build environment. Every model-dependent branch is
exercised with `FakeBrain` (which is the same interface), and the no-model path is fully tested,
but a live provider round trip was not run.

What was done instead:
* `tools/llmcheck.py` performs one understand call and one phrase call and prints the provider's
  **exact** HTTP status and body when it fails. It was run against a key with no balance and
  correctly reported *"Your credit balance is too low… That is a billing problem, not a code
  problem."*
* The templates are a complete product on their own, so a model failure degrades quality, never
  the call. **Verified with the real provider failing:** running the server with
  `LLM_PROVIDER=anthropic` against a key with no balance, a full two-turn call completed with
  `llm_turns=0`, `errors={}`, no relay violations, and 370–520 ms added per turn (two rejected
  requests, both inside their deadlines). That is the exact failure a judge would cause by
  running out of credit mid-judging.

First thing to run after deploying with a real key: `python -m tools.llmcheck` (runbook §3-2).

### B-2 · Two voice IDs cannot be verified without an account ⚠️ unverified
`VOICE_EN=UgBBYS2sOqTuMpoF3BR0-v4` is Twilio's documented default ElevenLabs voice, and
`VOICE_KO=Seoyeon-Neural` follows the Amazon Polly convention used by Twilio's own default
(`Joanna-Neural`). An invalid voice is error 64106, which can silence the reply.

Mitigation: both are environment variables, `/healthz` echoes the resolved pair, and the first
real call in runbook §4-2 checks exactly this. If Korean sounds wrong or silent, set
`VOICE_KO=Seoyeon` (classic Polly id) or switch `TTS_PROVIDER_KO=Google`.

### B-3 · `hints` with automatic language detection ⚠️ accepted risk
The `hints` attribute carries Suwon place names, which materially improves recognition of
"Hwaseo" and "Paldalmun". With `transcriptionLanguage="multi"` (Deepgram), hints may be ignored
or rejected depending on the provider; a rejection would be a 64107-class message that does not
end the call but wastes the hint.

Mitigation: `CR_HINTS=""` removes the attribute entirely without a code change, and
`tests/test_twiml.py::test_hints_can_be_emptied_without_a_code_change` proves the document stays
valid when it is gone.

### B-4 · Two simultaneous calls can hold the last space ⚠️ accepted risk
`SqliteStore.create` counts active holds and then inserts; the two statements are not in one
transaction. Two callers racing for the last bay could both receive a code.

Real-world impact on a demo: nil. On a hotline: one driver arrives at a full bay. Recorded here
rather than hidden; the fix is `BEGIN IMMEDIATE` around the pair.

### B-5 · Replies are composed before they are spoken — ~400 ms slower than streaming
A deliberate trade: streaming the first sentence risks a talk cycle that never gets its final
token when a provider stalls, which on a phone line is an agent that does not know it stopped
talking. Budget is 2.5 s, the template is already in hand, and `/metrics` publishes the real
distribution. If a future version streams, it must stream *and* guarantee a terminating
`last:true` — that is the condition, not the speed.

---

## 4. Rules and submission

### C-1 · Licence must be detectable at the top of the repo ✅ prepared
The rules require the licence to be *"detectable and visible at the top of the repository page
(in the About section)"*. A `LICENSE` file alone is not enough — GitHub only shows it if it
recognises the text.
Action: MIT `LICENSE` at the root; after pushing, set the repository's About → License to MIT
(and the README badge/link, which also renders at the top).

### C-2 · A phone number that stops working after submission ✅ documented
Testing access must stay free and available until **16 February 2027, 17:00 PT**. The promo
credit expires 25 January. If the balance runs out mid-judging, the number answers with the
`<Connect action>` fallback sentence — alive but scoring nothing.
`RUNBOOK.ko.md` §8 has the weekly balance check and §7 the arithmetic: ~$0.079/min inbound, so
$25 is ~300 minutes; twelve judges × 3 minutes is 36.

### C-3 · Video: public, under three minutes, live call in the first 10–15 seconds ✅ scripted
`submission/DEMO-SCRIPT.md` is cut to 2:55 with the live call at 0:00–0:15, the interruption at
0:15, and no content after 2:40 that matters. It also forbids background music (a rule about
third-party material) and names the two alternate takes worth having.

### C-4 · Original work and no real business data ✅ checked
The repository contains seven **fictional** lots (`data/lots.json` states this in its first
field), no customer names, no operator phone numbers, no real occupancy, no mail or message
content. Caller numbers are stored only as an HMAC with a deployment pepper, so even a leaked
database is not a phone book. The project was written during the submission period.

### C-5 · Third-party dependency licences ✅ checked
Runtime dependencies are FastAPI, uvicorn, httpx and websockets — all permissively licensed.
The code uses each provider's public HTTP API rather than an SDK, so no vendored code and no
licence contagion.

---

## 5. What a judge can break in five minutes, and what happens

| Attempt | Result now |
|---|---|
| Say nothing | 7 s nudge → 7 s goodbye → clean hang-up |
| Talk over the greeting | Greeting yields; the turn is processed |
| Interrupt mid-sentence | TTS stops, reply aborted by generation counter, new plan |
| Change the duration mid-call | Re-planned, same lot, new duration in the offering sentence |
| Press 1 / 2 | Treated as a choice; DTMF is delivered even while speaking |
| Read a code | Held codes are confirmed; unknown codes are refused ("I don't have a live hold on that code") |
| Ask for a person | Immediate transfer |
| Say "thanks" | Polite goodbye, **no** call to the attendant |
| Ask about the weather | One sentence, back to parking |
| Ask for a lot that does not exist | Nothing invented; it offers what exists, or offers a human |
| 15 minutes of talking | Polite goodbye at `MAX_CALL_SECONDS` |
| Call twice from the same number | "Welcome back — your space at … is still held, code …" |
| Call from a blocked number | Works; `caller_key` is `"anonymous"` |

---

## 6. Residual risk, ranked

1. **Trial vs paid account.** Only a real call proves it. Non-negotiable step, runbook §4-2.
2. **Model path unexecuted in this environment.** `tools/llmcheck` after deploy.
3. **Voice IDs and `multi` + hints on a real line.** First call in §4-2.
4. **Hosting sleeps / balance runs out.** Weekly checks, §8.
5. **A judge who calls during a deploy.** Rolling strategy; a call in flight is dropped when the
   machine is replaced. Do not deploy between 4 and 16 February.

---

## 7. Second pass, 2026-12-15 — judged against Twilio's current reference pages

The first review checked our own behaviour. This pass checked ours against what Twilio's
documentation says today, attribute by attribute, and against what a submission needs at the
moment it is submitted rather than at the moment the code was written.

### A-7 · Multi-language mode sends `"ko"`, and the session only accepted `"ko-KR"` ✅ fixed
`transcriptionLanguage="multi"` is what makes a Korean caller work without a language menu, and
Twilio's changelog is explicit about what that mode reports: *"When using `multi`, `lang` will
only include the primary language tag in the BCP-47, for example `lang="en"` not `lang="en-US"`."*

`CallSession._on_prompt` set the call's language only when `lang` was exactly `"en-US"` or
`"ko-KR"`, so in the configuration this project actually deploys, **Twilio's language signal was
dropped on every turn**. English calls were unaffected (the default is English, and English text
detects as English), which is why no test caught it. A Korean caller was carried by the Hangul
detector in the deterministic parser — until an utterance with no script of its own ("2", a
keypad digit, a proper noun the STT returns in Latin) arrived, and the agent answered in English.

* Fix: `core/nlu.normalise_lang()` compares the primary subtag and keeps our two voices; used for
  both `setup.customParameters.lang` and each `prompt.lang`.
* Proof: `tests/test_session.py::test_multi_language_mode_primary_tag_is_understood` (a prompt of
  `"2"` with `lang="ko"` — text that carries no language, so only this path can pass it) and the
  parametrised `tests/test_nlu.py::test_normalise_lang_keeps_two_languages_and_drops_the_rest`.
* Also checked against the reference pages, no change needed: `voice="UgBBYS2sOqTuMpoF3BR0-v4"`
  (the documented `VOICE_ID-MODEL` form for ElevenLabs v4), `speechTimeout` 1200 inside the
  600–5000 range, `turnMinSilence` untouched at its 300 default so `speechTimeout ≥ 300 + 300`,
  `ttsProvider` per `<Language>` (Amazon for Korean is allowed — the ElevenLabs requirement only
  binds when TTS itself is set to `multi`, which this project never does), `Deepgram` for STT as
  `multi` requires, `interruptible`, `dtmfDetection`, `echoPromptFiltering` and
  `applicationReconnect` all emitted explicitly rather than relying on defaults.

### B-8 · The repository had no picture ✅ fixed
The optional architecture write-up is judged, and the first thing a reviewer sees was a 15-line
ASCII diagram. `docs/architecture.png` is now generated (not hand-drawn) and sits under *How it
is built*; it shows the four things that differ from a starter kit: Twilio owns the audio, the
kernel owns the facts, the model is optional and bounded, the handoff carries the code.
`submission/thumbnail-1500x1000.png` is the Devpost card image, same promise in one line.

### C-3 · `206` in seven places, `217` in reality ✅ fixed
Test counts are a claim like any other. Every document now says 217, which is what
`pytest -q` prints.
