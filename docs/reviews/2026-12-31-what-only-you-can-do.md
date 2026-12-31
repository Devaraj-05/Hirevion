# What only you can do

Everything here needs your accounts, your money, a real device, a real person or a lawyer. The product works without most of it on your PC; what it is needed for is said each time.

## 1. To start the updated product on your PC

1. **ElevenLabs key.** The main checkout's `.env` doesn't have it yet. In `D:\Deva\Hirevion` run `npx -y @elevenlabs/cli@latest onboard connect`. Without it the interviewer speaks with the backup voice.
2. **New keys.** Run `uv run hv env-sync`. It makes the keys that are missing. **Keep a copy of `HV_BACKUP_KEY` and `HV_PROTECTED_DETAILS_KEY` somewhere else:** without them no backup and no protected answer can be read again.
3. **File storage.** Run `uv run hv storage-init` once more (a new rule for browser uploads), and restart the gateway.
4. **Code runner.** Run `uv run hv code-images` once. `uv run hv code-runner` must be running whenever candidates run code.

## 2. Before the first real candidate

| What | Why |
|---|---|
| A data agreement with ElevenLabs. Or set `HV_STT_BACKUP=none` and `HV_TTS_PROVIDER=deepgram` | Candidates' voices may reach them |
| A lawyer reads the consent texts, the policies and the Hindi notice. Eight questions are ready in `docs/legal/consent-and-dpdp.md` | They were written without one |
| Real addresses for support, grievances and security | They are placeholders |
| Decide how long transcripts, scores, profiles and email records are kept | Nothing deletes them by itself |
| Confirm the vendors' prices and the budget of $50 a month per organisation | They were read on 22 December. The budget stops AI work when it is used up |
| One real voice interview from beginning to end, and two people who score 10 interviews | Nobody has done this with the real AI and voices yet |
| Somebody outside tests the security. The package is ready in `docs/security/outside-test-package.md` | An own test isn't enough for enterprise customers |

Anyone who agreed to the older privacy policy is asked again, because the text changed on 24 December.

## 3. With a date

| By | What |
|---|---|
| **28 February 2027** | Upgrade to OpenAI SDK 3 and livekit-agents 1.9 (two known weaknesses), and the Windows app's `p256` library to 0.14. All are accepted only until then, and a test fails afterwards. A session with me can do this; you only have to start it |
| **1 April 2027** | Replace `gpt-5.4-nano` in development: OpenAI switches it off. `gpt-5-mini` is already gone there and only runs through Azure on OpenRouter |
| **12 November 2027** | SAP SuccessFactors ends its old sign-in for integrations |

Also try production's models (`gpt-6-luna`, `gpt-6.1-terra`) once with a real key.

## 4. Real devices and people

- **A Mac:** one interview in Safari and one in Chrome (question 132). It is the only audit item that waits for you.
- **An iPhone:** the page for the phone camera.
- **The photo check:** a real webcam and a real ID. Raise the lowest accepted app version before you switch it on.
- **A blind tester with NVDA:** the list is in `docs/runbooks/accessibility.md`.
- **A native Hindi speaker:** `docs/languages/hindi-review.md`. Hindi stays a trial until then, and until `hv eval-interviews --live` has run.
- **Two listeners** for the voice sheet (`hv voice-sheet`) and **20 speakers** for the hearing test (`hv eval-stt`).
- **Real recordings** for measuring phone and eye detection (`docs/evals/recording-guide.md`). Phone detection is weak today.
- **Real resumes** that people agreed to share, labelled by two people (`docs/evals/labelled-resumes-guide.md`), and later the outcomes of 30 or more hires.
- **Calendar files** in a real Outlook and Google Calendar.

## 5. Accounts and purchases

| For | What |
|---|---|
| The Windows app without a warning | A signing certificate, about $150 to $300 a year plus a token (`docs/runbooks/desktop-signing.md`). Register each release's fingerprint, and choose a place to download the app from |
| Email that arrives | DNS records, checked with `hv domain-check`; a mail provider that reports bounces; open one invitation in Gmail and Outlook (`docs/runbooks/candidate-email.md`) |
| Text messages | Twilio, MSG91 or Meta; DLT registration in India; WhatsApp's approval of the texts. They are only in English |
| Sign-in for companies | One try each with Entra ID, Okta and Google Workspace |
| Applicant tracking systems | A real account at each: Greenhouse, Workday, SAP, and iCIMS (partners only) |
| The cloud | An Azure subscription, a quota request, a domain and a first deployment (`docs/runbooks/cloud-deployment.md`). List prices are about $2,764, $5,949 or $14,749 a month for the three sizes, before AI, speech and tax. It has never been applied for real |

## 6. In production

- The code runner belongs on its own machine with gVisor (never tried), with a Valkey user that sees only `hv:code:*`.
- Backups belong on another disk or machine. Time one restore before you promise anybody a recovery time.
- Set `HV_STORAGE_PUBLIC_ORIGIN`, `HV_LIVEKIT_PUBLIC_URL`, `HV_API_TRUSTED_PROXIES`, `HV_MAIL_DKIM_SELECTORS` and `HV_MAIL_RETURN_PATH_DOMAIN`.
- The gateway must let `/api/v1/mail/preferences/*` and `/api/v1/careers/*` through, the latter up to 11 MB.
- Webhooks need a fixed outgoing address if customers filter by address.
- Alerts need a real mail server or webhook.
- Before a customer with many interviews at the same time: `uv run hv load-interviews --interviews 10,25,50` in staging. On your PC, 50 at once passed without sound, but with sound it is full at four (`docs/runbooks/load-testing.md`).
- LiveKit's own cloud doesn't record on the server in this version; your own server does.

## 7. Your decisions

- Which organisations may use interviews in a browser. It is off by default.
- Whether customers in the EU are planned. The file for the EU AI Act has nine open points, and logs would have to be kept for at least 183 days.
- Whether the cloud's own tests (`infra/tests`) join the full check.

## 8. Good to know

- **An invitation no longer holds a password.** This reverses your wish of 10 December, because the audit asked for it. The candidate chooses one by a link.
- A candidate may reconnect once. That also holds while they wait for help or for the interviewer.
- "Past candidates" is empty until people agree to be found again.
- Career pages have no own domain, no captcha to choose and no feed for job boards.
- The first AI-written coding tests should be read by a person, and the score bands are first guesses.
