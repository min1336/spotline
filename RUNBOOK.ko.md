# 스팟라인 실행 런북 (운영자용)

Twilio Voice AI 해커톤 · Track 1 · 마감 **2027-01-25 17:00 PST = 1/26(화) 10:00 KST**
이 문서는 코드를 이미 완성된 상태에서, **전화번호를 사서 심사위원이 걸 수 있게 만드는 데까지** 필요한 순서만 담았습니다. 위에서부터 그대로 하면 됩니다.

> 모든 날짜·금액은 Twilio/Devpost 공식 페이지에서 확인한 값입니다(2026-12-12 확인). 규정은 바뀔 수 있으니 제출 직전에 §9 체크리스트로 한 번 더 확인하세요.

---

## 0. 결론부터 — 남은 일 5개

| # | 할 일 | 소요 | 비용 | 막히면 |
|---|---|---|---|---|
| 1 | Twilio 계정 + **프로모 코드 신청** | 10분 | $0 | **12/23~1/3 발급 중단** → 그 전에 신청하면 연휴 전에 받는다. 마감은 1/22 |
| 2 | 코드로 **업그레이드** (트라이얼로는 Conversation Relay 불가) | 10분 | $0 (코드 $25) | 코드 처리 3영업일 |
| 3 | **배포** (Fly.io, 잠들지 않게) | 20분 | ~$2/월 | Render 유료 인스턴스 |
| 4 | **번호 구매 + Voice URL 연결** | 10분 | $1.15/월 | — |
| 5 | **실통화 테스트** → 영상 촬영 → Devpost 제출 | 2~3시간 | 통화료 몇 센트 | `python -m tools.preflight`로 대체 검증 |

1~4는 하루면 끝납니다. 마감이 6주 남았으니 **12월 안에 4번까지 끝내 두면** 그 뒤로는 영상과 제출문만 남습니다.

---

## 1. Twilio 계정과 프로모 코드

### 1-1. 계정

1. https://www.twilio.com/try-twilio → **가입 단계는 카드 없이** 가능(이메일 인증 → 휴대폰 인증 → 프로젝트 정보).
2. 트라이얼 조건: **30일**, 무료 음성 **75분**, 카드 불필요.
3. **중요:** 트라이얼 계정은 **Conversation Relay와 Agent Connect를 쓸 수 없습니다.** 이 프로젝트는 Conversation Relay 기반이므로 **업그레이드가 필수**입니다. (근거: 대회 공식 규칙 §4 — "Some Twilio features, including Conversation Relay, are not available on trial accounts.")
4. **업그레이드에는 결제수단(카드 또는 PayPal)과, 일부 계정은 정부 발급 신분증 업로드까지 요구됩니다.** 즉 "카드 없이 끝까지"는 어려울 수 있습니다. 프로모 코드를 업그레이드 단계에서 초기 잔액으로 넣는 흐름이지만, 결제수단 단계가 마지막에 있습니다(§1-3).

### 1-2. 프로모 코드 ($25, 1인 1개)

1. 신청서: **<https://forms.gle/ovVrkQKSnznaJCSC8>** — Devpost Resources 탭의 `Request your $25 promo code` 링크(Google Form).
2. **신청 마감: 2027-01-22 12:00 PT = 1/23(토) 05:00 KST.** 2026-12-13에 Devpost Resources 원문으로 재확인했다. (이전 판의 "12/22 마감"은 오기다.)
3. **선착순, 소진 시 종료.** 신청이 지급을 보장하지 않는다.
4. **12/23 ~ 1/3은 연휴로 발급 중단**(신청서 문구 기준, Resources는 1/4까지). 그 사이 신청분은 복귀 후 일괄 심사. 정상 처리 영업일 3일.
5. 코드 **만료: 2027-01-25 17:00 PT** (= 제출 마감 시각). 심사 기간(2/4~2/16)에는 쓸 수 없으므로 **크레딧을 미리 넣고 심사 기간 통화료를 거기서 쓰는 구조**다.
6. **신청 전 조건**: Devpost에서 이 해커톤에 **등록(Join hackathon)** 되어 있어야 한다. 2026-12-13 확인 시 계정 `min1336`은 **미등록**이었다(페이지에 `Join hackathon` 버튼이 그대로 있음).
7. **본인인증 필수**: Didit으로 **정부 발급 신분증 사진 + 얼굴 사진**을 제출하고 승인돼야 코드를 받는다. 이 단계는 본인만 할 수 있다.

**신청서 필드 (2026-12-13 실제 화면에서 확인, 전부 필수)**

| 필드 | 넣을 값 | 비고 |
|---|---|---|
| First Name / Last Name | Devpost 설정 화면과 동일하게 | 신분증과 같은 표기 |
| Date of Birth | 신분증과 동일 | 연도는 "2026/2027"이 아니라 태어난 해 |
| Devpost Email | 이 해커톤에 등록한 메일 | 등록 여부 먼저 확인 |
| Devpost Profile URL | `devpost.com/<username>` | 설정의 username |
| Country of Residence | `South Korea (Republic of Korea)` | 목록에 있음 |
| New or current Twilio customer | `New Twilio customer` | |
| Is your Twilio account a Trial Account? | `Yes` (가입 직후 신청) | 업그레이드 후 신청하면 `No`. **이 답이 지급 방식(메일 코드 vs 계정 입금)을 가른다** |
| Your Twilio Account SID | `AC…` 34자 | Console 대시보드 Account Info. **Auth Token은 절대 붙여넣지 않는다** |
| Which hackathon track | `Track 1 (The Voice AI Agent)` | |
| What are you building (2~3문장) | 아래 영문 3문장 | |
| Twilio Terms of Service | 체크 | |
| Identity verification 동의 | 체크 | 신분증·얼굴 사진 촬영 동의 |
| Currency | Console 잔액 옆 통화와 같게 (기본 `USD`) | 틀리면 코드가 안 먹는다 |

**"What are you building"에 넣을 문장**

> Spotline is a parking hotline that answers a real phone call, finds a space that fits the caller's car, holds it for ten minutes and reads out the barrier code — in English or Korean. The language model only rephrases; every number the caller hears is checked against the live lot data before it is spoken. It is built for drivers around Suwon Station in Korea, where signs are optimistic and narrow lots turn away tall cars.

**이름 표기 주의**: 인증은 신분증 사진과 얼굴을 대조하므로, 여권으로 인증하면 Devpost 이름도 로마자(`Minhyeok Kim`)로 맞추는 편이 안전하다. 주민등록증이면 한글 표기 그대로 둔다.

### 1-3. 업그레이드 + 코드 등록

대회 규칙 문구는 *"To redeem a promo code, Entrants apply it when they upgrade their trial account"* 입니다. Twilio 도움말의 업그레이드 절차는 다음과 같습니다(2026-12-15 확인).

1. Console 좌상단 **Upgrade** → **법적 이름·전화번호** 입력 → (일부 계정은) **정부 발급 신분증 업로드**
2. 신원 유형(개인/사업자)과 주소 입력 → 세금 번호(개인이면 "없음" 선택)
3. **Fund your account** 단계에서 **Promo Code**를 선택하고 코드 입력 (이 단계에서 코드가 초기 잔액이 됩니다)
4. **Payment Method** 단계 — 카드 또는 PayPal. **Auto Recharge를 켜면 결제수단이 반드시 필요**하고, 끄면 잔액이 0이 되어도 자동 청구되지 않습니다. 결제수단 없이 업그레이드가 끝나는지는 **계정에서 직접 확인해야 합니다**(Twilio 문서가 이 부분을 명확히 말하지 않음).
5. 이미 업그레이드된 계정이라면 **Billing → Overview → Add more funds → Redeem promo code** 탭에서 코드를 잔액에 직접 넣을 수 있습니다(이 경로는 결제수단이 필요 없습니다).

**경고:** 코드 금액을 넘는 사용료는 등록된 결제수단으로 청구됩니다. §7 비용표를 보고 심사 기간 사용량을 관리하세요. 결제수단을 등록하지 않으면 잔액이 0이 될 때 통화가 끊깁니다 — 심사 기간에는 그것도 0점 사유입니다.

---

## 2. Conversation Relay 켜기

1. Console → **Voice → Settings → Privacy & Security**.
2. *"These features are subject to the predictive and generative AI/ML features addendum"* 약관 **동의 → Save**.
   - 이 단계를 건너뛰면 Conversation Relay 호출이 실패합니다. 에러 메시지가 불친절해서 "왜 안 되지"로 몇 시간을 태우는 지점입니다.

---

## 3. 배포 — 잠들지 않는 서버

**왜 Fly.io인가:** 무료 티어 웹 서비스(Render free, Railway trial 등)는 일정 시간 요청이 없으면 **잠듭니다.** 심사위원이 새벽에 걸면 첫 연결이 30초 이상 걸리거나 그냥 실패합니다. 음성 대회에서 이건 0점 사유입니다. Fly는 `min_machines_running = 1`로 항상 깨어 있게 할 수 있고 월 $2 수준입니다.

### 3-1. 배포

```bash
# 이 폴더(contests/twilio-voice-ai)에서
fly auth login
fly launch --no-deploy --name spotline        # fly.toml이 이미 있으니 --no-deploy로 덮어쓰기 방지
# fly.toml 확인: auto_stop_machines = false, min_machines_running = 1  ← 반드시 이 값
fly volumes create spotline_data --size 1     # SQLite 보관용 (재배포해도 보류 코드 유지)
fly secrets set \
  TWILIO_AUTH_TOKEN=... \
  PUBLIC_BASE_URL=https://spotline.fly.dev \
  GEMINI_API_KEY=... \
  ADMIN_TOKEN=$(openssl rand -hex 16) \
  CALLER_HASH_PEPPER=$(openssl rand -hex 16)
fly deploy
curl https://spotline.fly.dev/healthz | python3 -m json.tool
```

`PUBLIC_BASE_URL`은 **Twilio가 호출하는 주소와 글자 하나까지 같아야** 합니다. 다르면 서명 검증이 어긋납니다(기본값 `SIGNATURE_MODE=warn`이라 통화는 되지만 로그에 mismatch가 쌓입니다 — 실통화 성공 후 `enforce`로 올리세요).

### 3-2. 모델 키

| 제공자 | 무료로 시작 | 비고 |
|---|---|---|
| **Gemini** | 무료 티어 있음 | 가장 먼저 시도할 것. `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-2.5-flash` |
| OpenAI | 소액 크레딧 필요 | `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-4.1-mini` |
| Anthropic | 크레딧 필요 | `LLM_PROVIDER=anthropic` |
| 없음 | $0 | `LLM_PROVIDER=none` — **템플릿만으로 완전한 통화가 됩니다.** 목소리는 덜 자연스럽지만 끊기지 않습니다 |

키를 넣은 뒤 **반드시**:

```bash
fly ssh console -C "python -m tools.llmcheck"
```

키가 틀렸거나 잔액이 없으면 이 명령이 **정확한 이유**를 출력합니다. (모델이 죽어도 통화는 템플릿으로 굴러가기 때문에, 확인하지 않으면 "목소리가 좀 밋밋한데?"로만 보입니다.)

---

## 4. 번호 구매와 연결

### 4-1. 번호

1. Console → **Phone Numbers → Buy a number**.
2. **Voice** 체크, 국가 **United States** 권장($1.15/월). 한국 번호는 개인에게 잘 팔지 않고, 심사위원 대부분이 미국에서 겁니다.
3. 구매한 번호 클릭 → **Voice Configuration**:
   - *A call comes in* → **Webhook** → `https://spotline.fly.dev/voice` → **HTTP POST**
   - *Call status changes* → 비워둠

### 4-2. 첫 실통화 (순서 지키기)

1. 먼저 **자기 폰으로 직접** 겁니다.
2. 인사가 나오는지 확인: *"Spotline. N spaces at Hwaseo Station West right now. Where are you headed?"*
3. **말이 없을 때** 7초 후 *"Are you still there?"* 가 나오는지 확인 (가장 중요).
4. *"I'm near Hwaseo, two hours, SUV with a roof box"* → 보류 제안 → *"yes"* → **4자리 코드**.
5. 게이트 고장 시나리오 → *"the barrier won't open"* → *"yes"* → **양도(transfer)**.
6. 안 되면 `https://spotline.fly.dev/healthz` 와 `fly logs`를 봅니다. 대부분 원인:
   - Addendum 미동의 → 64101/64110 계열 에러
   - `PUBLIC_BASE_URL` 불일치 → 서명 mismatch
   - `OPERATOR_NUMBER` 미설정 → 양도 대신 안내 문구(정상 동작, 설정하면 전화 연결)
   - **어느 음성에서도 소리가 안 나면** TTS 제공자 문제입니다. 영어는 기본이 ElevenLabs인데 계정에서 막혀 있으면 통화가 조용히 실패합니다. 코드 수정 없이 시크릿만 바꿔 대체합니다:
     ```bash
     flyctl secrets set -a spotline TTS_PROVIDER_EN=Amazon VOICE_EN=Joanna-Neural
     ```
     한국어는 처음부터 Amazon(`Seoyeon-Neural`)이라 영향이 없습니다.
   - 한국어가 영어로 답하면 `prompt.lang`이 `"ko"`(multi 모드의 주 태그)인지 확인합니다. 2026-12-15 이후 코드는 이 값을 정상 처리합니다(`core/nlu.normalise_lang`).

---

## 5. 운영(양도) 번호

`OPERATOR_NUMBER` 는 **게이트 고장 시 연결될 실제 사람 번호**입니다.

- 본인 휴대폰으로 넣어두면 데모에서 "관리인" 역할을 직접 할 수 있습니다(영상 촬영에 유리).
  다만 **심사 기간(2/4~16)에는 심사위원이 차단기 시나리오를 시험하면 그 폰이 울립니다**(시차 무관).
  그래서 상시 운영에는 두 번째 Twilio 번호(월 $1.15, 프로모 크레딧으로 결제)를 사서 그 번호의
  음성 응답을 TwiML Bin(`"Hwaseo lot office — barrier trouble, go ahead"`)으로 두는 쪽을 권합니다.
  영상 촬영 때만 본인 폰으로 바꿔 진짜 사람 목소리를 담는 식이 가장 좋습니다.
- 비워두면 양도 대신 "관리인 연결이 지금 어렵습니다" 문구로 안전하게 떨어집니다.
- 실제 주차장 사업 번호를 공개 repo에 넣지 마세요. **시크릿으로만** 넣습니다.

---

## 6. 심사위원이 걸기 전 점검 (제출 24시간 전)

```bash
# 1) 코드가 그대로 도는지 (Twilio 없이, 10초)
python -m tools.preflight        # RESULT: PASS 여야 함
python -m pytest -q              # 217 passed

# 2) 배포가 살아있는지
curl -s https://spotline.fly.dev/healthz | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['ok'], d['twiml_lint'], d['brain'])"

# 3) 실제로 걸어보기 (본인 폰) — §4-2의 4단계를 그대로
```

체크:

- [ ] `min_machines_running = 1`, `auto_stop_machines = false` (fly.toml + `fly status`)
- [ ] `/healthz`의 `ok`가 `true`, `twiml_lint`가 빈 배열
- [ ] `brain.enabled`가 `true` (모델을 쓸 경우)
- [ ] 무음 7초 → 되묻기 → 7초 → 정상 종료
- [ ] 끼어들기(중간에 말 자르기) → 즉시 멈추고 다시 응답
- [ ] 키패드 1/2 → 선택으로 처리
- [ ] 한국어 통화 → 한국어 응답
- [ ] 양도 시나리오 → 관리인 폰 벨
- [ ] 심사 기간(2/4~2/16) 내내 번호 유지 — **번호를 해지하지 말 것**

---

## 7. 비용 (2026-10 기준 공시 요금)

| 항목 | 단가 |
|---|---|
| Conversation Relay | **$0.07/분** |
| 수신 통화(미국 local) | $0.0085/분 |
| **합계(수신 기준)** | **약 $0.079/분** |
| 번호 유지 | $1.15/월 |
| 발신(콜백 트리거 사용 시) | $0.014/분 + CR |

- **$25 크레딧 ≈ 300분 이상** 통화. 심사위원 12명이 각 3분씩 걸어도 36분입니다. 충분합니다.
- 단, 심사 기간은 **2/4~2/16**이고 프로모 코드는 **1/25에 만료**됩니다. 크레딧은 만료 전에 계정에 넣고, 그 뒤 사용료는 그 잔액에서 차감됩니다.
- 촬영용으로 30분쯤 쓰고, 남은 잔액을 심사 기간에 남겨두세요.

---

## 8. 심사 기간 운영 (2/4 ~ 2/16)

| 확인 | 주기 | 방법 |
|---|---|---|
| 서버 생존 | 하루 1회 | `curl -s https://.../healthz | head -c 120` |
| 통화 품질 | 3일에 1회 | 본인 폰으로 §4-2 4단계 |
| 크레딧 잔액 | 주 1회 | Console → Billing (바닥나면 통화가 죽습니다) |
| 모델 키 잔액 | 주 1회 | `fly ssh console -C "python -m tools.llmcheck"` |

크레딧이 바닥나면 Conversation Relay가 실패하고, 그러면 `<Connect action>` 폴백 문구만 나옵니다 — 최소한 "죽은 번호"는 아니지만 점수는 잃습니다. **잔액 경고를 걸어두세요.**

---

## 9. 제출 체크리스트 (Devpost)

- [ ] 저장소 **공개**, README 최상단 렌더링, **MIT 라이선스가 About 영역에 보임** (규정상 "repo 페이지 상단에서 감지 가능"해야 함 — `LICENSE` 파일 + GitHub About의 license 표시)
- [ ] 영상 **공개(Public)**, **3분 미만**, 첫 10~15초에 실제 통화
- [ ] 제출 폼에 **전화번호** 기입 (또는 아웃바운드 트리거 + 토큰)
- [ ] 텍스트 설명에 "무엇을, 누구를 위해, Twilio를 어떻게" — `submission/SUBMISSION.md` 그대로 사용
- [ ] 아키텍처 문서 링크 (`ARCHITECTURE.md`)
- [ ] 개인정보 없음: 실제 전화번호·고객사·메일 원문·실제 주차장 데이터가 repo/영상/스크린샷에 없는지
- [ ] 영어 오탈자 검수 (모든 제출 자료는 영어)
- [ ] Devpost는 **임시저장**으로 두고 마지막에 직접 제출 버튼 (자동화하지 않음)
- [ ] 제출 후 **번호를 해지하지 않음**

---

## 10. 했으면 안 되는 것 / 하지 않은 것

- **외부 계정 가입·번호 구매·Devpost 제출은 이 작업에서 하지 않았습니다.** (지시대로)
- 실제 주차장 사업 데이터(미스터 주차왕 고객사·요금·번호)는 repo에 넣지 않았습니다. `data/lots.json`은 **가상의 7개 주차장**입니다.
- 심사위원 번호나 개인정보를 수집하는 기능은 없습니다. 발신 트리거는 토큰 + 국가 제한 + IP당 시간당 3회로 잠가두었습니다.

---

## 11. 막혔을 때

| 증상 | 원인 | 조치 |
|---|---|---|
| 전화를 걸면 바로 끊김 | Addendum 미동의 / TwiML 오류 | `/healthz`의 `twiml_lint`, `fly logs` |
| 인사는 나오는데 반응 없음 | WebSocket 미연결 | `PUBLIC_BASE_URL`이 `https`인지, `/healthz`의 `ws_url` 확인 |
| 첫 마디가 3초 넘게 늦음 | 모델 지연 | `LLM_PHRASE_TIMEOUT_MS` 낮추기(예: 1800), 또는 `LLM_MODEL` 더 빠른 것으로 |
| 목소리가 기계 같음 | `LLM_PROVIDER=none`으로 떨어짐 | `tools.llmcheck` |
| 한국어가 영어로 나옴 | `STT_LANGUAGE=multi` 아님 / `<Language>` 누락 | `.env`와 `/healthz`의 voices 확인 |
| 양도가 안 됨 | `OPERATOR_NUMBER` 미설정 | 시크릿 설정 후 `fly deploy` |
| 갑자기 통화가 안 됨 | 크레딧 소진 | Billing 확인 |
