# Technical documentation

In the order of Annex IV of Regulation (EU) 2024/1689. It says in short what each part is and links to the full description, which is kept with the code. **State:** 2026-12-23, before the first release.

## 1. General description

**(a) Purpose, provider, version.** Hirevion helps an organisation hire: it compares resumes with a job's criteria and suggests an order, holds a spoken interview with a candidate by an AI interviewer, suggests scores for the answers with quotes, and notes events that may break the interview's rules. A person makes every decision. It is meant for hiring adults for skilled jobs. Its tests are in English; another interview language is offered only as far as [the language record](../../localisation.md) says. It isn't meant for promotions, dismissals or watching employees, for people under 18, or for deciding without a person. The provider's name, address and contact have to be filled in here before a release. The version is the desktop app's release number and the server's image digest ([releases](../../architecture/adr/0115-the-server-checks-the-app.md)).

**(b) What it works with.** Resume files and applicant tracking systems ([adapters](../../architecture/adr/0064-ats-integrations.md)); sign-in services; email; AI and speech companies over the internet ([which, for what](../../architecture/adr/0034-ai-routing-openrouter-nemotron.md); [the voice](../../architecture/adr/0113-the-interviewers-voice-and-its-backup.md)).

**(c) Software versions.** Fixed in the repository's lock files. The desktop app updates itself from signed releases ([how](../../architecture/adr/0019-desktop-packaging-and-updates.md)).

**(d) Forms.** A web app for the organisation, a web portal for candidates, a Windows app for the interview, a page for the phone used as a side camera, and an API.

**(e) Hardware.** The server side runs in containers. A candidate needs a Windows computer with a camera and microphone: [the exact requirements](../../../backend/core/src/hirevion_core/interviews/computer_requirements.json), checked by the app before the interview.

**(g), (h) Interface and instructions.** [Instructions for use](instructions-for-use.md).

## 2. How it is made and how it works

### (a) Development and what comes from others

Hirevion trains no model. It uses finished ones, and adds instructions, checks and arithmetic:

| Model | From | What it does | Where it runs |
|---|---|---|---|
| Language models (OpenAI in production) | A supplier | Read job descriptions and resumes, write questions, lead the interview, judge answers | At the supplier |
| Speech recognition and voice (Deepgram, ElevenLabs) | A supplier | Turn speech into words, and the interviewer's words into a voice | At the supplier |
| `blaze_face_short_range.tflite` | Google MediaPipe | Finds how many faces there are, where and how large | On the candidate's computer |
| `face_landmarker.task` | Google MediaPipe | Points of the face, of which the direction of the eyes and head is used | On the candidate's computer |
| `efficientdet_lite2.tflite` | Google MediaPipe | Finds persons, phones, laptops, screens and remote controls | On the candidate's computer; the server, for the phone's camera |
| `pose_landmarker_lite.task` | Google MediaPipe | Whether the hands are in view | The server |

[A test](../../../tools/devcli/tests/test_eu_ai_act.py) fails when a model is added and not listed here.

### (b) The logic, and what it aims for

**Screening.** The AI reads a resume without the person's name and details and finds evidence for each criterion. The score is then arithmetic, always the same for the same evidence: required skills 35%, experience 25%, responsibilities 15%, projects 10%, education 10%, preferred skills 5%, unless the organisation sets other weights ([scoring](../../architecture/adr/0097-scoring-ranking-shortlist.md), [eligibility](../../architecture/adr/0095-eligibility-engine.md)). Missing information is "unknown" and goes to a person.

**The interview.** Fixed rules decide what comes next; the model words it. Questions come from the job and the resume, at three levels ([the engine](../../architecture/adr/0030-interview-engine.md), [questions](../../architecture/adr/0108-questions-a-recruiter-can-trust.md)).

**The evaluation.** The transcript of each answer is judged from 0 to 10 on eight points, each with a quote that is checked: `relevance`, `correctness`, `completeness`, `technical_depth`, `reasoning`, `clarity`, `communication`, `evidence`. "Communication" is how well the content was explained; accent, fluency and grammar must not count ([rules](../../architecture/adr/0031-evaluation-and-governance.md), [fairness](../../architecture/adr/0107-fair-and-explained-scores.md)). Code is read by the AI and never run ([coding](../../architecture/adr/0033-coding-answers-without-execution.md)).

**What is noticed from the cameras and the microphone.** This is everything; each is an event with a time, for a person to look at ([severities](../../architecture/adr/0032-proctoring-engine.md)):

| Event | What it says |
|---|---|
| `FACE_ABSENT`, `MULTIPLE_FACES`, `FACE_TOO_FAR`, `FACE_TOO_CLOSE`, `CAMERA_OBSTRUCTED` | How many faces the camera sees and whether they can be seen well |
| `GAZE_DEVIATION`, `GAZE_CALIBRATED`, `GAZE_CALIBRATION_FAILED` | Looking away from the screen for a long time, and whether the eye check worked |
| `PHONE_DETECTED`, `SECONDARY_SCREEN_DETECTED` | A phone or a second screen in the picture |
| `UNEXPECTED_PERSON_DETECTED`, `ADDITIONAL_SPEAKER_DETECTED` | Another person seen or heard |
| `CANDIDATE_LEFT_VIEW`, `HANDS_OUT_OF_VIEW`, `UNUSUAL_MOVEMENT`, `THIRD_EYE_VIEW_CHANGED` | What the phone's camera sees of the place |
| `CAMERA_DISCONNECTED`, `CAMERA_RECONNECTED`, `MIC_DISCONNECTED`, `MIC_RECONNECTED`, `THIRD_EYE_DISCONNECTED`, `THIRD_EYE_RECONNECTED` | A device went away or came back |

Nobody is identified by their face or voice, no face is compared with another, and nothing is inferred about emotions, character or background. The faces' data stays on the candidate's computer; only the events and, for some, a still picture are sent.

**Trade-offs made.** Fewer false alarms were preferred to finding every phone ([measured](../../architecture/adr/0112-measured-vision-thresholds-and-evidence-rules.md)). Showing the evidence was preferred to one simple verdict. No score was preferred to an uncertain one.

### (c) Architecture

[The master plan's component designs](../../../MASTER_IMPLEMENTATION_PLAN.md) and the [decision records](../../architecture/adr/README.md).

### (d) Data

Hirevion trains nothing, so Article 10 applies to the **testing** data only (Article 10(6)). Candidates' data isn't used to train or test anything, except resumes people gave for that purpose.

| Set | What it is | Origin and labels | Gaps |
|---|---|---|---|
| [Labelled answers](../../../backend/core/src/hirevion_core/evaluation/eval_set) | 42 answers, 18 pieces of code, 35 pairs of right and broken code, 10 answers said twice | Written for Hirevion; one label each | Invented; no second labeller; no real speech |
| [Screening scenarios](../../evals/2026-12-screening-v2.md) | 192 invented candidates for 4 jobs | Generated; the label is how they were made | Software jobs only; perfectly readable |
| Synthetic resumes | 200 files | Generated | No real layouts |
| [Pictures of phones](../../evals/2026-12-vision.md) | 69 photos | Free stock photos, labelled by hand | Not interviews; lighting and rooms of others |
| [Eye movement](../../evals/2026-12-gaze.md) | 96 generated people | Computed | No real eyes, glasses or skin tones |
| Resumes of the organisation's own | None yet | [How to collect and label](../../evals/labelled-resumes-guide.md), with consent | To be collected |

**Representative of the people it is used on?** No, not yet: nothing here comes from real candidates.

### (e) Oversight

[Human oversight](human-oversight.md).

### (f) Changes planned in advance

None. A new model, prompt or scoring rule is a change of its own, has to pass the labelled set, and gets a version.

### (g) Validation and tests

The commands, all repeatable: `hv eval-interviews`, `hv eval-consistency`, `hv eval-questions`, `hv eval-screening`, `hv eval-resumes`, `hv eval-vision`, `hv eval-gaze`, `hv eval-stt`, `hv eval-agreement`, `hv bias-check`. Reports are in [docs/evals](../../evals/2026-12-22-interviews-mock.md), each with its date, versions and whether a real model took part. They aren't signed by a responsible person yet, which Annex IV asks for.

### (h) Security

[The threat model](../../security/threat-model.md): organisations kept apart in the database, device-bound sign-in, signed updates, checked uploads, sealed credentials. Against tricks aimed at the AI: risk R11 in the [register](risk-register.md#r11-a-resume-or-an-answer-manipulates-the-ai). No outside penetration test yet.

## 3. Capabilities and limits

### Accuracy and its measures

**Measured** means with real models on data like the real thing. That is true of nothing in the first four rows.

| Part | Measure | Aim | Known today |
|---|---|---|---|
| Reading resumes | Share of fields right (F1) | 0.90; contact details 0.95 | **Not measured** ([report](../../evals/2026-10-resume-parse.md)) |
| Ranking | How well the order matches the labels (NDCG@10) | 0.80 | 1.00 on invented candidates with a stand-in for the AI: it shows that the arithmetic is right, not that real resumes are ranked well ([report](../../evals/2026-12-screening-v2.md)) |
| Scoring answers | Agreement with the labels (weighted kappa) | 0.60 | **Not measured with a model.** 0.91 with a stand-in, which shows only that the pipeline works ([report](../../evals/2026-12-22-interviews-mock.md)) |
| Same answer, same score | Largest difference over five runs | 1 of 10 points | **Not measured with a model** ([report](../../evals/2026-12-22-consistency-mock.md)) |
| Speech recognition, by accent | Wrong words | - | **Not measured** ([guide](../../evals/stt-guide.md)) |
| Finding a phone | Found; right when it says so | At most 1 false alarm an hour at an ordinary desk | When sure: finds 26 to 27% of phones, and 81 to 85% of what it calls a phone is one, on stock photos ([report](../../evals/2026-12-vision.md)) |
| Looking away | False alarms | None | None in 72 hours of generated interviews; real people not measured ([report](../../evals/2026-12-gaze.md)) |
| Scores against what happened later | Rank correlation inside a job | - | Shown in the product once 30 people are known ([how](../../architecture/adr/0133-scores-beside-what-happened.md)) |

**For specific groups of people:** not measured at all. [The plan](bias-examination.md).

**Unintended outcomes and risks:** [the register](risk-register.md). **What the input must be:** resumes as PDF, Word, text and similar, readable, in English unless the job's language settings say otherwise; a quiet room and a camera that sees the face, for the interview.

## 4. Why these measures

- **NDCG@10** for a ranking, because recruiters read from the top and a mistake there costs most.
- **Weighted kappa** for scores, because it takes away agreement by luck and counts a miss by two points more than a miss by one.
- **Share of verified quotes**, because a score without evidence can't be checked by the person who decides.
- **False alarms per hour** before phones found, because a false alarm falls on an honest person.
- **The impact ratio and score gaps** for groups, because regulators use them.

Accuracy alone would mislead: most people aren't hired, so a system that rejects everybody would be right most of the time.

## 5. Risk management

[The risk register](risk-register.md).

## 6. Changes over the system's life

Every decision is an [architecture record](../../architecture/adr/README.md) with its date, and every change of code is in the version history. [The status page](../../STATUS.md) lists what was finished when.

## 7. Standards

No harmonised standard is applied. The Commission's page names EN 18286 (quality management) as published in the Official Journal; those on risk, data, logs, transparency, oversight, accuracy, robustness and security are being written. What is used instead: the solutions described here, WCAG 2.2 AA for accessibility, and STRIDE for threats.

## 8. EU declaration of conformity

None. It can't be made before the [open points](README.md#open-points) are closed.

## 9. Watching it in use

[Monitoring and serious incidents](monitoring-and-incidents.md).
