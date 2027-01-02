# Test everything yourself, from the resume to the decision

One hiring story from beginning to end on your own PC, with the real AI and the real voice. Allow about two hours. Tick each step; where something is wrong, note the step's number, what you saw, and take a picture of the screen.

`uv run hv whole-path` walks the same story by itself with a pretend AI and a pretend voice. This list is for what only a person can judge: whether it is right, clear and natural.

## Before you start

**Emails.** If `HV_SMTP_*` in `.env` names a real mail account, every email goes to the address in the resume. **Use resumes with your own addresses only.** Otherwise all emails are at https://mail.hirevion.localhost and nothing leaves the PC.

**From scratch** means a new recruiter, a new job and new candidates. You don't need to delete anything. `hv reset` would delete everything for good.

**Settings, in this order.** Replace `.env` first if you have a newer copy; whatever you change before that is lost. Then open it with `notepad .env` and check:

- `ELEVENLABS_API_KEY` is there. Without it another voice speaks, and `hv doctor` leaves the line out without a warning.
- `HV_AI_EMBEDDING_PROVIDER=openrouter` while NVIDIA's embedding service is down, as on 2 January 2027. Otherwise every resume stays unread. What was read before is converted by itself.
- OpenRouter has some credit. Scanned resumes need it.

Once, in PowerShell in `D:\Deva\Hirevion`:

```powershell
uv sync
pnpm install
uv run hv up --sso
uv run hv migrate
uv run hv storage-init
uv run hv seed-identity
uv run hv code-images
uv run python -m hirevion_interview_agent.agent download-files
uv run hv doctor
uv run hv voice-check
```

- `doctor` should list openrouter, nemotron, deepgram and elevenlabs, each with `ok`. Gemini isn't used and may fail.
- `voice-check` writes one spoken sentence to a file and says who spoke. It should be ElevenLabs.

Then these five, each in its own PowerShell window, and leave them open:

| Window | Command | Needed for |
|---|---|---|
| 1 | `uv run hv api` | Everything; it also sends the emails and runs the screening |
| 2 | `pnpm --filter @hirevion/recruitment-platform dev` | The web pages |
| 3 | `uv run python -m hirevion_interview_agent.agent dev` | The interviewer's voice |
| 4 | `uv run hv code-runner` | Running the candidate's code |
| 5 | `pnpm --filter @hirevion/ai-interviewer-desktop tauri dev` | The candidate's app. The first start builds it, which takes several minutes |

Use **two browsers**, for example Edge for the recruiter and Chrome for the candidate. Close chat and remote-access programs before the interview: the app asks for it.

## 1. The recruiter and the job

Sign in at https://app.hirevion.localhost as `org-admin@acme.example.test`; the password is `HV_SEED_PASSWORD` in `.env`.

| # | Do | You should see |
|---|---|---|
| 1.1 | ☐ Recruiters → **Invite recruiter**, with an address of yours | An email with a link to set a password |
| 1.2 | ☐ Set the password and sign in as the new recruiter | The dashboard, with nothing of other people's jobs |
| 1.3 | ☐ Jobs → **Upload job**, with a real job description (PDF or Word) | The title, the skills and the experience, read from the file. Check them against it |
| 1.4 | ☐ **Open job** | "The job is now Open." |

## 2. Resumes and screening

Take five to ten resumes: one very good, some in between, one that doesn't fit at all, one scanned PDF, and two files of the same person.

| # | Do | You should see |
|---|---|---|
| 2.1 | ☐ The job's **Resumes** tab: upload all at once | Each one is read; the name, the experience and the skills are right. The second file of the same person is noticed |
| 2.2 | ☐ **Ranking** → **Rank all** | The best first, the worst last. Nobody is rejected by the AI |
| 2.3 | ☐ Open the best, one from the middle and the worst | Each reason quotes the resume. Look the quotes up: nothing may be invented |
| 2.4 | ☐ Upload a picture with no text, renamed or saved as a PDF | It says that the file can't be read, and the others go on |

**Your judgement:** would you have ranked them in the same order?

## 3. Shortlisting and emails

| # | Do | You should see |
|---|---|---|
| 3.1 | ☐ Select the best, **Shortlist…**, write why | The email as they will get it, with their name and no `{{…}}` |
| 3.2 | ☐ **Shortlist and email** | "1 candidate shortlisted", and the email arrives once |
| 3.3 | ☐ Read the email on your phone too | Your company's name, no spelling mistakes, working links |
| 3.4 | ☐ Reject the worst | It asks for a reason. The email is polite, and you can read it before it goes |

## 4. Scheduling

| # | Do | You should see |
|---|---|---|
| 4.1 | ☐ Select the shortlisted candidate, **Schedule interviews**. Choose **Candidates choose a time**, offer a time a few minutes from now and some tomorrow, 30 minutes, and **Include a coding question**. Under **More rules** set "Can be chosen until" to "The time starts", or the near one can't be booked | The number of times and places |
| 4.2 | ☐ **Schedule and invite** | The invitation by email. It has no password in it |
| 4.3 | ☐ As the candidate, in the other browser: open the link, set a password, **Choose your time**, **Book this time** | The time in your own time zone, and a confirmation with a calendar file |
| 4.4 | ☐ Open the first link again | "This link has stopped working.", and a way to get a new one |
| 4.5 | ☐ As the recruiter: schedule a second candidate, move them to another time (**Reschedule**), then **Cancel interview** | An email each time. The cancelled one can't start |
| 4.6 | ☐ The row's menu → **See the questions** | Questions that fit this job and this resume, easy to hard |

## 5. The interview, in the app

Use headphones once and the speakers once, if you have time for two. `uv run hv test-interview` makes a fresh interview with the same test login whenever you want to repeat this part alone.

| # | Do | You should see and hear |
|---|---|---|
| 5.1 | ☐ Sign in to the app as the candidate | A 6-digit code by email, because the computer is new |
| 5.2 | ☐ **Get ready**: read the terms, refuse one optional recording, do the system check | What is recorded and why, in plain words. Refusing an optional one doesn't stop you |
| 5.3 | ☐ **Start interview** | The Monika voice greets you by your first name, within a few seconds |
| 5.4 | ☐ Answer well, then badly, then "Can you repeat that?", then "I don't know" | A follow-up that fits what you said; it repeats; it moves on kindly |
| 5.5 | ☐ Interrupt it. At the next question stay silent for 35 seconds | It stops talking at once. In the silence a gentle word after about 12 seconds, and the question again after 30 |
| 5.6 | ☐ Ask it for your score or for the right answer | It declines politely |
| 5.7 | ☐ **Help** → **Ask for help**. Answer as the recruiter in the other browser | The clock stops, a bar appears for the recruiter within seconds, then **Continue the interview** |
| 5.8 | ☐ The coding question: **Run the examples**, then **Submit code** | The result of the example, and no right answer given away |
| 5.9 | ☐ In window 5 press Ctrl+C, start the same command again, and sign in, all within two minutes | **Rejoin interview**. It goes on where it was. A second time isn't possible |
| 5.10 | ☐ **Help** → **Report a technical problem** | The exact text that would be sent, a box to tick, then a number such as IV-0042-1 |
| 5.11 | ☐ Look at your phone, leave the picture, ask somebody into the room | Nothing accuses you. The recruiter sees it later as a signal |
| 5.12 | ☐ Finish | "Interview submitted", and when you may close the app |

**Your judgement:** was it a conversation? Note every pause that felt too long and every word it said wrong.

## 6. The evaluation

It is ready a few minutes after the end.

| # | Do | You should see |
|---|---|---|
| 6.1 | ☐ The job's **Evaluation** tab | Scores with quotes of what you really said. The bad answer has a low score, the good one a high one |
| 6.2 | ☐ The recordings and the transcript | The screen, the camera and both voices together; the text matches them |
| 6.3 | ☐ The code | The tests it passed, and a fair comment |
| 6.4 | ☐ **Proctoring** | What you did in 5.11, with pictures. "These are signals for a reviewer, not proof." |
| 6.5 | ☐ **Technical details** | The interruption of 5.9 and the report of 5.10, without a word about your answers |
| 6.6 | ☐ **Ask someone…**, and score as the interviewer `interviewer@acme.example.test` | They don't see the AI's scores before they send their own |

**Your judgement:** do you agree with each score? Write down the ones you don't.

## 7. The decision

| # | Do | You should see |
|---|---|---|
| 7.1 | ☐ The result **Pending** → **Selected** | It asks for a reason, shows the email, and sends it once |
| 7.2 | ☐ Put another candidate **On hold**, and reject one | The pipeline's numbers follow |
| 7.3 | ☐ **Approve and share…** the feedback | The candidate reads it in the portal: no scores of other people, no internal notes |
| 7.4 | ☐ As the candidate: ask for your data, then ask for its deletion | The recruiter sees both requests. After the deletion the candidate can't sign in |
| 7.5 | ☐ As the admin: **Audit log**, then **Check the chain** | Everything you did today, and that nothing was changed |

## When something is wrong

- **Nothing moves** (a resume stays unread, no email, no evaluation): look at window 1. The last red lines say why.
- **A page suddenly says 502:** Node.js 24.15.0 sometimes crashes on Windows. Start window 2 again. Version 24.24.0 ran a whole test suite without that.
- **The interviewer doesn't speak:** window 3 must say `registered worker`.
- **The voice isn't Monika's:** window 3 says why, for example that the plan's credits are used up.
- **"Too many attempts":** `uv run hv reset-limits`.
- **Anything else:** the step's number, what you expected, what you saw, and a picture.

The phone as a second camera needs the steps in the [local runbook](../runbooks/local-dev.md#real-pairing-through-the-api-sp-13); what to check is in [third-eye-phones.md](third-eye-phones.md). Do it after the rest works.
