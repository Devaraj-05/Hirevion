# Audit completion checklist

This tracks the 91 open items from the [product audit](2026-12-22-product-audit.md) of 22 December 2026. The audit itself is not changed.

| | Total | Done | Built, needs you | Built, being checked | Started | Not started |
|---|---|---|---|---|---|---|
| Part 1: partially implemented | 68 | 27 | 0 | 0 | 10 | 31 |
| Part 2: not implemented | 23 | 2 | 0 | 0 | 2 | 19 |
| All | 91 | 29 | 0 | 0 | 12 | 50 |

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

- [ ] **Q17. What computer does the candidate need?** One list of computer requirements is used by the invitation, the portal and the app's check.
  - Started, waiting for its turn.
- [ ] **Q18. What network speed is needed?** 5 Mbps minimum and 10 Mbps recommended are published everywhere.
  - Started, waiting for its turn.
- [ ] **Q19. Does the app check the network before the interview?** The check measures upload speed, jitter, packet loss and a real media connection.
  - Started, waiting for its turn.
- [ ] **Q20. Does the AI voice speak correctly?** The pronunciation list has 100+ technical terms, with a tool that makes a listening sheet.
- [ ] **Q21. Does the voice break on a slow network?** After a drop, the interviewer repeats what the candidate missed, and the slow-network test is part of the project.
  - Started, waiting for its turn.
- [ ] **Q22. How quickly does it reply?** The slow parts of a reply are reduced and measured, with a budget for each step.
- [ ] **Q23. How accurate is speech-to-text?** `hv eval-stt` measures word and technical-term errors on recordings, including Indian English.
- [ ] **Q69. Is there someone the candidate can reach for help?** A candidate can ask for live help during the interview, and the recruiter is told at once.
- [ ] **Q160. What if an AI provider is down?** Speech-to-text and the AI voice have a backup vendor.

### Desktop, proctoring and recordings

- [ ] **Q117. Does it catch hidden overlay tools?** Known overlay tools are in the catalogue, and a test tool window proves that hidden windows are found.
  - Started, waiting for its turn.
- [ ] **Q121. Does it detect a phone in view?** Phone detection has a labelled test set format, a measuring tool and tuned settings.
  - Started, waiting for its turn.
- [ ] **Q122. Does it track eye movement?** Eye tracking has a measuring tool, and weak calibration is never used as evidence.
  - Started, waiting for its turn.
- [ ] **Q123. Does the phone as a second camera work?** The phone camera flow is tested in real mobile browser engines, and reconnects by itself.
  - Started, waiting for its turn.
- [ ] **Q127. Can a modified app cheat the checks?** The server checks the app's version and integrity and re-checks what the app reports.
- [ ] **Q129. Can recordings be played back?** Recordings are assembled and played back end to end with ffmpeg.
  - Started, waiting for its turn.

### Screening

- [ ] **Q30. How accurate is screening?** `hv eval-screening` accepts your own labelled resumes and reports real accuracy.
- [ ] **Q31. How efficient is screening?** Time and cost for 1,000 resumes are measured and recorded.
- [ ] **Q32. Is the scoring standard comparable with enterprise platforms?** Scores can be compared with real hiring results, and a job with too many mandatory skills shows a warning.
- [ ] **Q99. Can it handle 1,000 resumes for one job?** A 1,000-resume batch is tested end to end.
- [ ] **Q100. What if the embedding model changes?** Every stored vector records its model. Different models are never compared, and old vectors are rebuilt.
- [ ] **Q105. Does it read resumes in other languages?** The resume's language is detected, common Indian and European languages are read, and the original quotes are kept.

### Web app, email and scheduling

- [ ] **Q36. Is Round 1 shortlisting covered?** Each job can have its own rounds (for example Round 1, Round 2, HR).
- [ ] **Q39. Does the web app cover everything an admin needs?** Admin pages exist for branding, retention, integrations, API keys, AI usage, proctoring policy, interview defaults and analytics.
- [ ] **Q40. Does it cover everything a recruiter needs?** Recruiters can message candidates, search all candidates and use calendar links.
- [ ] **Q42. How do I send bulk mail to shortlisted candidates?** 'Email selected' sends one private email per person, with templates, a preview and a status for each.
- [ ] **Q44. Is delivery reliable?** Bounces are recorded and shown, and bulk sending reuses its connection.
- [ ] **Q45. Is everything covered end to end?** An automated run covers the whole path in the real web app and the real desktop interface.
- [ ] **Q103. Does it connect to other hiring systems?** The integrations page is back, with a connection test for every provider.
- [ ] **Q109. Can candidates pick their own time?** Candidates can book a slot from times the recruiter offers.
- [ ] **Q111. Is the password in the invitation email safe?** The invitation has a one-time link instead of a password.
- [ ] **Q164. Can other systems use an API?** API keys and outgoing webhooks can be managed in the web app.

### Security, law and operations

- [ ] **Q140. Is enterprise sign-in supported?** Single sign-on and provisioning are tested end to end against a real identity server.
  - Started, waiting for its turn.
- [ ] **Q149. Is consent valid under India's DPDP Act?** Consent is asked per purpose. Optional items can be refused without losing the interview.
- [ ] **Q150. Is it ready for the EU AI Act?** The EU AI Act file exists: risks, human oversight, logs, accuracy and notices.
- [ ] **Q153. How many users can it serve?** The load test has a recorded result with several workers, and analytics is cached.
- [ ] **Q154. How many interviews can run at once?** 10, 25 and 50 interviews at once are load-tested on the mock AI, with a sizing guide.
- [ ] **Q156. Is there a backup and recovery plan?** Backups run on a schedule and a restore is tested automatically.
- [ ] **Q158. Can problems be seen in production?** Alerts reach a person by email or a webhook.
- [ ] **Q159. Are AI costs controlled?** Every AI call has a cost, and budgets count interviews too.
- [ ] **Q163. Is it accessible?** Automated accessibility checks cover every page of the web app, the portal and the desktop interface.
- [ ] **Q165. Are the user-facing policies ready?** Policies are linked where consent is given, and versioned.

## Part 2: the 23 items not implemented

### Interviewer

- [x] **Q47. What happens if the candidate says nothing?** A silent candidate is prompted, then the question is repeated, then the microphone is checked, then the interview moves on.
  - Note: The waiting times are worth judging in one real voice interview.
- [x] **Q48. What if the candidate asks "Can you hear me?"** 'Can you hear me?' and 'Hello?' get an answer and don't use up the question.
- [ ] **Q59. Can the interview be in Hindi or another language?** An interview can be held in Hindi, chosen when scheduling, with the design ready for more languages.

### Coding

- [ ] **Q13. Does it work out the solution and check for the same algorithm?** Each coding question stores accepted approaches with their complexity, and the answer is compared with them.
- [ ] **Q14. Does it say correct, partially correct or incorrect?** The result says correct, partially correct or incorrect, with a reason.
- [ ] **Q79. Is the code run against test cases?** Code is run against test cases in a locked-down sandbox.

### Recruiter tools

- [ ] **Q84. Can candidates be compared side by side?** Two to four candidates can be compared side by side.
- [ ] **Q102. Can I search old candidates for a new job?** Past candidates can be searched for a new job, respecting consent and retention.
- [ ] **Q104. Can candidates apply through a careers page?** Each organisation has a careers page with an application form.
- [ ] **Q115. Are there in-app notifications?** The web app has a notification centre with preferences.

### Email and messages

- [ ] **Q108. Is there a calendar invitation?** Interview emails carry a calendar invitation.
- [ ] **Q112. Are selection and rejection emails sent?** Shortlist, selection and rejection emails exist and are sent only when a person decides.
- [ ] **Q113. Are texts or WhatsApp messages sent?** Text and WhatsApp messages can be sent through a provider, only to people who agreed.
- [ ] **Q114. Is the sending domain protected against spoofing?** The sending domain is checked for SPF, DKIM and DMARC, with a setup guide.

### Fairness and identity

- [ ] **Q95. Does it measure bias between groups?** Candidates can volunteer protected details, stored apart from hiring data and reported only as group figures.
- [ ] **Q124. Does it verify the candidate is the right person?** The candidate's photo and ID photo are taken at the start, and a person compares them.

### Desktop

- [ ] **Q131. Is the installer trusted by Windows?** Installers are signed in the release build once a certificate is supplied.
- [ ] **Q132. Does it run on Mac, Linux or in a browser?** Candidates on Mac or Linux can take the interview in a browser when the recruiter allows it.
- [ ] **Q135. Can the desktop app be built today?** The desktop app and its installer build on this PC.
  - Started, waiting for its turn.
- [ ] **Q136. Do recording uploads give way to the live voice?** Recording uploads slow down to protect the live voice.
  - Started, waiting for its turn.

### Operations

- [ ] **Q151. Has it been security-tested by outsiders?** An internal security test is done and fixed, and a package is ready for an outside tester.
- [ ] **Q157. Is it deployed in the cloud?** Cloud infrastructure is written as code and validated.
- [ ] **Q161. How much does one interview cost?** The cost of each interview is calculated and shown.
