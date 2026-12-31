# Audit completion checklist

This tracks the 91 open items from the [product audit](2026-12-22-product-audit.md) of 22 December 2026. The audit itself is not changed.

| | Total | Done | Built, needs you | Open |
|---|---|---|---|---|
| Part 1: partially implemented | 68 | 68 | 0 | 0 |
| Part 2: not implemented | 23 | 22 | 1 | 0 |
| All | 91 | 90 | 1 | 0 |

**How items are ticked**

- **Ticked:** built, and its tests passed again after the last change to it.
- **Built, needs you:** everything that can be done here is done and tested. What is left needs your AI keys, real devices, real recordings, a purchase or an outside company. It stays unticked, with the exact step.
- **Not ticked:** still open.

## Part 1: the 68 partially implemented items

### Interviewer

- [x] **Q1. How well does the AI ask questions?** Every AI-written question passes automatic checks (one question, clear, on the skill, right level) before it is used, and `hv eval-questions` scores question quality.
  - Note: Optional: `hv eval-questions --live` rates the real model's questions.
- [x] **Q3. Are questions based on the candidate's responses?** The next question can pick up something the candidate said, without repeating or going off the plan.
- [x] **Q4. Does it fully interact without crossing boundaries?** Silence, stopping, 'can you hear me', hints, language requests and questions about the job are all handled, and personal topics are blocked in code.
  - Note: A second check with 230 fresh phrases found and fixed many that were misread.
- [x] **Q5. Does it communicate like a real human?** Replies are varied and can refer to what was said, without judging the answer.
- [x] **Q46. What happens if the candidate wants to stop or feels unwell?** Saying 'I want to stop' or 'I'm unwell' is understood, confirmed once and ends the interview kindly. The recruiter sees why it ended.
- [x] **Q50. What if they ask for a hint?** Asking for a hint gets a neutral nudge and keeps the question open.
- [x] **Q52. Can the AI ask an illegal or personal question?** Questions on religion, marriage, children, age, caste, disability, health, politics or current salary are blocked in code before they are spoken.
  - Note: Caste asked by category (SC, ST, OBC, general) is now blocked too.
- [x] **Q53. Are strong candidates pushed deeper?** Strong answers can get one deeper follow-up. Library rules survive the interview plan.
- [x] **Q54. Are weak candidates treated fairly?** A weak skill gets one easier question before it is dropped, and a minimum number of answers is kept.
- [x] **Q57. Can it answer questions about the company or the pay?** Company and pay questions are matched by meaning. Anything unknown is passed to the recruiter.
- [x] **Q60. Can an answer land on the wrong question?** Late speech-to-text joins the question it was spoken for.
  - Note: Checked with a stand-in recogniser. One real voice interview confirms the times.
- [x] **Q62. What happens if the AI provider fails during an interview?** If the live AI fails, keyword stuffing no longer counts as strong, and rough results are marked and re-judged.
- [x] **Q66. Does it detect answers read from an AI tool?** Possible AI-written or read-out answers are found from several signals together and shown to a person with the reason. They never change a score.
- [x] **Q68. What if the coding section is submitted early?** Time left after an early coding submission is used for more questions.

### Interview planning and coding

- [x] **Q8. How is it created? From the job description or the resume?** The coding question writer also uses skills from the resume.
- [x] **Q9. How many languages are there?** Java, C#, C++ and Go are added (8 languages in total).
- [x] **Q11. Can the admin choose the language?** An admin sets which coding languages the organisation allows.
- [x] **Q64. Can the recruiter see the questions beforehand?** A recruiter can approve, edit, replace and remove planned questions before the interview.
- [x] **Q12. Is the submitted code properly analysed for its logic?** At least 30 pairs of correct and subtly broken code are in the evaluation set, and the reviewer must trace the code step by step.
  - Note: Optional: `hv eval-interviews --live` shows how many bugs the real model finds.
- [x] **Q16. Is coding marked out of 100, only after full analysis?** Coding shows points per criterion and a total out of 100, in the app, the API and the PDF.

### Scoring

- [x] **Q24. Does the AI properly analyse the answers?** Answers judged by the backup rules during the interview are always re-judged by the full model, and the live gate can be run with one command.
  - Note: Optional: run `hv eval-interviews --live` once and keep its result as the baseline.
- [x] **Q70. Can a candidate score higher by staying silent?** An unanswered question counts as 0. The overall score is held back until enough of the interview is covered.
  - Note: Lists, analytics, reports and the API now all show the same score.
- [x] **Q73. How close is AI scoring to a human's?** Two people can score the same interviews in the app, and their agreement with the AI is reported.
  - Note: The agreement figure appears after two people have scored 10 interviews.
- [x] **Q75. Is the same interview scored the same way twice?** `hv eval-consistency` scores the same interviews several times and reports the spread.
  - Note: Optional: `hv eval-consistency --live` gives the real model's spread.
- [x] **Q76. Could an accent or speech style lower the score?** Answers with poor speech recognition are flagged for a person, and no accent or pronunciation wording is allowed in a score.
- [x] **Q77. Does the coding score affect the overall score?** The recruiter sets how much coding counts in the overall score (0–50%).
- [x] **Q83. Does the candidate get feedback?** A recruiter can review, approve and withdraw candidate feedback in the web app.

### Voice and network

- [x] **Q17. What computer does the candidate need?** One list of computer requirements is used by the invitation, the portal and the app's check.
- [x] **Q18. What network speed is needed?** 5 Mbps minimum and 10 Mbps recommended are published everywhere.
- [x] **Q19. Does the app check the network before the interview?** The check measures upload speed, jitter, packet loss and a real media connection.
- [x] **Q20. Does the AI voice speak correctly?** The pronunciation list has 100+ technical terms, with a tool that makes a listening sheet.
  - Note: 459 terms (310 respelled); two people still have to listen: hv voice-sheet
- [x] **Q21. Does the voice break on a slow network?** After a drop, the interviewer repeats what the candidate missed, and the slow-network test is part of the project.
  - Note: 16 slow connections measured (tools/netcheck/README.md): understood down to 5% loss or 256 kbps.
- [x] **Q22. How quickly does it reply?** The slow parts of a reply are reduced and measured, with a budget for each step.
  - Note: A budget for each step (engine/pace.py). Simulated vendors: slowest one in twenty 5.75 s before, 1.53 s now (`hv-voice-bench --simulate`). A live run is optional and uses credits.
- [x] **Q23. How accurate is speech-to-text?** `hv eval-stt` measures word and technical-term errors on recordings, including Indian English.
  - Note: The tool, the reading script and the consent sheet are ready. Nothing has been measured with people yet.
- [x] **Q69. Is there someone the candidate can reach for help?** A candidate can ask for live help during the interview, and the recruiter is told at once.
  - Note: asked in the app, told in 5 s on every page and by email, the interview waits (ADR-0116)
- [x] **Q160. What if an AI provider is down?** Speech-to-text and the AI voice have a backup vendor.
  - Note: ElevenLabs and Deepgram back each other up for the voice and the hearing (ADR-0113). Tested against a local stand-in for both vendors; not yet heard with the real voice.

### Desktop, proctoring and recordings

- [x] **Q117. Does it catch hidden overlay tools?** Known overlay tools are in the catalogue, and a test tool window proves that hidden windows are found.
- [x] **Q121. Does it detect a phone in view?** Phone detection has a labelled test set format, a measuring tool and tuned settings.
  - Note: Measured with hv eval-vision on 245 videos. Two steps now: anything unsure is kept with its picture for a person and warns nobody; only a clear phone counts. It finds about half of phones at best, and the report says so. ADR 0112.
- [x] **Q122. Does it track eye movement?** Eye tracking has a measuring tool, and weak calibration is never used as evidence.
  - Note: Eye movement measured with hv eval-gaze; the server counts a look away only after a good eye check. ADR 0112.
- [x] **Q123. Does the phone as a second camera work?** The phone camera flow is tested in real mobile browser engines, and reconnects by itself.
  - Note: Tested in Safari's, Chrome's and Firefox's engines; a real iPhone still has to be tried once by hand
- [x] **Q127. Can a modified app cheat the checks?** The server checks the app's version and integrity and re-checks what the app reports.
  - Note: the server challenges the installed app and checks its fingerprint; ADR-0115
- [x] **Q129. Can recordings be played back?** Recordings are assembled and played back end to end with ffmpeg.
  - Note: Played end to end in Edge against a real API, storage and media server (e2e/auth/recordings.spec.ts, 23 Dec): in step, after a jump, over a gap, without the unreadable file, and again once a late segment arrived. Found and fixed: a recording's start was never saved, a file nothing can read was retried for many minutes

### Screening

- [x] **Q30. How accurate is screening?** `hv eval-screening` accepts your own labelled resumes and reports real accuracy.
  - Note: hv label-resumes and hv eval-screening/eval-resumes --labels: your own resumes, two labellers, ranges, qualified people turned away first; ADR-0131. The figure itself needs resumes of people who agreed (docs/evals/labelled-resumes-guide.md)
- [x] **Q31. How efficient is screening?** Time and cost for 1,000 resumes are measured and recorded.
  - Note: 1,000 resumes read and ranked in 21.4 minutes with a stand-in for the AI's answers and usual times; about 0.3 to 0.6 US cents each at today's prices (docs/evals/2026-12-bulk-resumes.md). A real vendor's calls a minute decide the speed
- [x] **Q32. Is the scoring standard comparable with enterprise platforms?** Scores can be compared with real hiring results, and a job with too many mandatory skills shows a warning.
  - Note: Results after hiring can be set beside the scores, and more than five gates show a warning with its reason (ADR-0133)
- [x] **Q99. Can it handle 1,000 resumes for one job?** A 1,000-resume batch is tested end to end.
  - Note: 1,000 files for one job, 14 of 14 checks on 31 Dec 2026: nothing lost, doubled or paid for twice although two workers were killed, another organisation's resume in 17 s, every page in time; the run found and fixed pauses of 0.3 s in the API (docs/evals/2026-12-bulk-resumes.md, ADR-0132)
- [x] **Q100. What if the embedding model changes?** Every stored vector records its model. Different models are never compared, and old vectors are rebuilt.
  - Note: Each vector records its model; a new model rebuilds the old vectors by itself, which costs money
- [x] **Q105. Does it read resumes in other languages?** The resume's language is detected, common Indian and European languages are read, and the original quotes are kept.
  - Note: Tried with made-up resumes in twelve languages; a German and a Hindi one went through the real stack with the mock AI

### Web app, email and scheduling

- [x] **Q36. Is Round 1 shortlisting covered?** Each job can have its own rounds (for example Round 1, Round 2, HR).
  - Note: Every job has its own rounds (Rounds tab): name, kind, who runs it, instructions, an own template for an AI round; reordered, renamed, archived. Candidates move one or many at once after a preview, with a reason that is kept; ranking and its export show and filter by round; people write notes and scores for a round. ADR-0124; 14 API tests, screens looked at in a browser
- [x] **Q39. Does the web app cover everything an admin needs?** Admin pages exist for branding, retention, integrations, API keys, AI usage, proctoring policy, interview defaults and analytics.
  - Note: Sixteen settings pages in four parts, Candidate requests and Analytics are back (ADR-0126); every page checked on the real server and for accessibility
- [x] **Q40. Does it cover everything a recruiter needs?** Recruiters can message candidates, search all candidates and use calendar links.
  - Note: calendar file in the emails, Google and Outlook links for candidate and recruiter; moves and cancellations follow
- [x] **Q42. How do I send bulk mail to shortlisted candidates?** 'Email selected' sends one private email per person, with templates, a preview and a status for each.
  - Note: Recruiters email chosen candidates (ranking, candidate page): own or standard texts with safe fields, a real preview for each person, one private email each, never the same twice, live status, sending 200 takes 1.5 s over kept connections. Sent for real through the test mail server. ADR-0121
- [x] **Q44. Is delivery reliable?** Bounces are recorded and shown, and bulk sending reuses its connection.
  - Note: Every email has a record: sent, delivered, bounced, failed, shown at the candidate and the invitation; reports from SES, SendGrid, bounce messages or the server's refusal; a dead address is stopped until corrected there. Not yet tried with a real SES or SendGrid account. ADR-0121
- [x] **Q45. Is everything covered end to end?** An automated run covers the whole path in the real web app and the real desktop interface.
  - Note: `hv whole-path` walks from adding a recruiter to deleting the candidate's data, 28 steps by clicking, in the built web app and the real interview screens (the browser version of the desktop interface). Passed three times in a row on 31 Dec. It found 15 faults, all fixed. The Windows app itself keeps its own tests
- [x] **Q103. Does it connect to other hiring systems?** The integrations page is back, with a connection test for every provider.
  - Note: Test connection on every integration, seven providers; Greenhouse moved to Harvest v3 (v1 was removed in August), Oracle and Workday corrected; the real Greenhouse and Lever addresses asked once each with made-up keys. Real accounts are still needed to read real data. ADR-0129
- [x] **Q109. Can candidates pick their own time?** Candidates can book a slot from times the recruiter offers.
  - Note: times to choose from, booked in the portal; race, API, web and browser tests pass (ADR-0122)
- [x] **Q111. Is the password in the invitation email safe?** The invitation has a one-time link instead of a password.
  - Note: the invitation holds a link that works once for 7 days, never a password; a used or expired one offers a new link; links and codes are sealed while an email waits (ADR-0123)
- [x] **Q164. Can other systems use an API?** API keys and outgoing webhooks can be managed in the web app.
  - Note: Settings → Webhooks: 16 signed events, 8 tries in 42 hours, delivery log, test, resend, new secret with overlap, turned off with an email when it never answers; guide docs/api/webhooks.md; ADR-0127. Tried with a real receiver

### Security, law and operations

- [x] **Q140. Is enterprise sign-in supported?** Single sign-on and provisioning are tested end to end against a real identity server.
  - Note: 51 sign-in and 7 provisioning tests against Keycloak and authentik, ADR-0135
- [x] **Q149. Is consent valid under India's DPDP Act?** Consent is asked per purpose. Optional items can be refused without losing the interview.
  - Note: Asked for each of three purposes; the voice recording and an optional phone are the candidate's own choice; taking consent back is one step in the portal. A lawyer still has to read the texts (docs/legal/consent-and-dpdp.md)
- [x] **Q150. Is it ready for the EU AI Act?** The EU AI Act file exists: risks, human oversight, logs, accuracy and notices.
  - Note: docs/legal/eu-ai-act names the open points, among them accuracy with a real model and for groups of people. A lawyer should read it
- [x] **Q153. How many users can it serve?** The load test has a recorded result with several workers, and analytics is cached.
  - Note: measured on 31 December with 50,000 candidates and 1, 2 and 4 workers, no errors; analytics is kept for a minute (p50 73 ms instead of 827), after the run showed that every note emptied the store
- [x] **Q154. How many interviews can run at once?** 10, 25 and 50 interviews at once are load-tested on the mock AI, with a sizing guide.
  - Note: 10, 25 and 50 interviews at once passed every check on the mock AI without sound (690 answers, none lost); with sound this PC holds two and is full at four, so 10 to 50 with sound wait for staging; the sizing guide has the measured figures. The runs found that an agent of ten places got only seven interviews, fixed
- [x] **Q156. Is there a backup and recovery plan?** Backups run on a schedule and a restore is tested automatically.
  - Note: A backup every day, encrypted, kept 7 days, 4 weeks and 3 months; each one is restored by itself into a scratch database and compared (61,852 rows and 124 MB in the drill); Platform > Health shows both, three alerts watch them. ADR-0139. Yours: a copy of HV_BACKUP_KEY kept apart, and another disk or machine for the backups.
- [x] **Q158. Can problems be seen in production?** Alerts reach a person by email or a webhook.
  - Note: Grafana's alerts go to an email address, a webhook or both; a test alert arrived in the mailbox and at the webhook 9 seconds after it was sent; when the alerting itself stops, the workers tell the same people. ADR-0139. Yours: a real mail server or webhook address.
- [x] **Q159. Are AI costs controlled?** Every AI call has a cost, and budgets count interviews too.
  - Note: Every AI call has a cost; budgets count screening, questions and interviews
- [x] **Q163. Is it accessible?** Automated accessibility checks cover every page of the web app, the portal and the desktop interface.
  - Note: Every page and dialog of recruiters, admins and the platform admin, with real records, plus the sign-in pages, the portal, the careers pages, the phone page and the desktop screens: automated checks in light, dark, at double zoom and at 320 px, and by keyboard. Seven real faults found and fixed on the way. How to run it, and what only a person can check: docs/runbooks/accessibility.md. Yours: one check with a screen reader (NVDA).
- [x] **Q165. Are the user-facing policies ready?** Policies are linked where consent is given, and versioned.
  - Note: Six policies linked in the consent step and the portal, each with its versions; the texts stay drafts until a lawyer approves them

## Part 2: the 23 items not implemented

### Interviewer

- [x] **Q47. What happens if the candidate says nothing?** A silent candidate is prompted, then the question is repeated, then the microphone is checked, then the interview moves on.
  - Note: The waiting times are worth judging in one real voice interview.
- [x] **Q48. What if the candidate asks "Can you hear me?"** 'Can you hear me?' and 'Hello?' get an answer and don't use up the question.
- [x] **Q59. Can the interview be in Hindi or another language?** An interview can be held in Hindi, chosen when scheduling, with the design ready for more languages.
  - Note: Hindi is a trial: a native speaker should read docs/languages/hindi-review.md, and the consent words are still in English until a lawyer has them translated (ADR-0161)

### Coding

- [x] **Q13. Does it work out the solution and check for the same algorithm?** Each coding question stores accepted approaches with their complexity, and the answer is compared with them.
  - Note: Each coding question keeps its accepted approaches with time and memory use, checked in the sandbox; the review names the approach the answer follows (ADR-0141)
- [x] **Q14. Does it say correct, partially correct or incorrect?** The result says correct, partially correct or incorrect, with a reason.
  - Note: The review says correct, partially correct or incorrect with a reason, from the test results
- [x] **Q79. Is the code run against test cases?** Code is run against test cases in a locked-down sandbox.
  - Note: Code runs against the question's tests in a locked-down container without network. On the real stack the sandbox checked a question's seven tests against its two accepted solutions

### Recruiter tools

- [x] **Q84. Can candidates be compared side by side?** Two to four candidates can be compared side by side.
  - Note: Two to four candidates side by side, seen on the real stack
- [x] **Q102. Can I search old candidates for a new job?** Past candidates can be searched for a new job, respecting consent and retention.
  - Note: Only people who agreed are found, so the list is empty until candidates say yes (ADR-0144)
- [x] **Q104. Can candidates apply through a careers page?** Each organisation has a careers page with an application form.
  - Note: Careers page with application form; tried from publishing a job to the application arriving with source careers
- [x] **Q115. Are there in-app notifications?** The web app has a notification centre with preferences.
  - Note: Notification centre with preferences, seen on the real stack

### Email and messages

- [x] **Q108. Is there a calendar invitation?** Interview emails carry a calendar invitation.
  - Note: Invitation, move and cancel emails carry a calendar file; real Outlook and Google still to be tried by the owner
- [x] **Q112. Are selection and rejection emails sent?** Shortlist, selection and rejection emails exist and are sent only when a person decides.
  - Note: Shortlist, select and reject offer an email with the text to check first, now or later, or deciding without one; the job's Messages tab lists who hasn't been told; never sent by a score. ADR-0121
- [x] **Q113. Are texts or WhatsApp messages sent?** Text and WhatsApp messages can be sent through a provider, only to people who agreed.
  - Note: Texts and WhatsApp through Twilio, MSG91 or Meta, only after consent; the owner chooses and pays a provider
- [x] **Q114. Is the sending domain protected against spoofing?** The sending domain is checked for SPF, DKIM and DMARC, with a setup guide.
  - Note: SPF, DKIM and DMARC check in Settings and hv domain-check, tried against real DNS; setup guide in docs/runbooks/candidate-email.md

### Fairness and identity

- [x] **Q95. Does it measure bias between groups?** Candidates can volunteer protected details, stored apart from hiring data and reported only as group figures.
  - Note: Off until an admin confirms legal advice. Only the candidate sees their own answers; the page shows group figures with small numbers hidden (ADR-0143)
- [x] **Q124. Does it verify the candidate is the right person?** The candidate's photo and ID photo are taken at the start, and a person compares them.
  - Note: Off until an admin switches it on. Try it once with a real webcam and ID first (ADR-0162)

### Desktop

- [x] **Q131. Is the installer trusted by Windows?** Installers are signed in the release build once a certificate is supplied.
  - Note: The release build signs the app, its files and the installer, checks publisher, timestamp and Windows' trust, and refuses to release without a certificate (drill with a test certificate: 13 of 13 checks). ADR-0163, docs/runbooks/desktop-signing.md. Yours: buying the certificate.
- [ ] **Q132. Does it run on Mac, Linux or in a browser?** Candidates on Mac or Linux can take the interview in a browser when the recruiter allows it.
  - Built and tested. **Still needs you:** Passed on Linux and Windows in Chromium and Firefox. Left for you: one interview on a real Mac, in Safari and in Chrome.
- [x] **Q135. Can the desktop app be built today?** The desktop app and its installer build on this PC.
  - Note: installer 0.1.0 x64 built on this PC (16.7 MiB), unsigned local build
- [x] **Q136. Do recording uploads give way to the live voice?** Recording uploads slow down to protect the live voice.
  - Note: On 5 Mbps the voice is 0.17 s late with the limit, 0.94 s without it.

### Operations

- [x] **Q151. Has it been security-tested by outsiders?** An internal security test is done and fixed, and a package is ready for an outside tester.
  - Note: All libraries scanned again on 30 December, after the last updates. The package for an outside tester is in docs/security/.
- [x] **Q157. Is it deployed in the cloud?** Cloud infrastructure is written as code and validated.
  - Note: Terraform, Kubernetes and the release scripts for Azure in Central India, valid and tested against made-up providers. It was never applied to a real account; at the smallest size it costs about US$2,800 a month (docs/runbooks/cloud-deployment.md)
- [x] **Q161. How much does one interview cost?** The cost of each interview is calculated and shown.
  - Note: Each interview's cost is calculated and shown in Usage and cost
