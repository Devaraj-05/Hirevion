# ADR-0106: An interviewer that listens

- **Status:** Accepted (C9); amends ADR-0030 (the interview engine) and ADR-0104 (what happens when nothing is heard)
- **Date:** 2026-12-22
- **Sub-project:** C9, the completion of the 2026-12-22 product audit (questions 3, 4, 5, 46, 47, 48, 50, 52, 53, 54, 57, 60, 62, 66 and 68)
- **Request:** the product owner, 2026-12-22: complete every item of the product audit.

## Context

The audit walked the interviewer through what people really say and do. The engine asked good questions in a sensible order, and heard almost everything as an answer:

- "I want to stop" and "I'm not feeling well" were graded as weak answers. "Can you hear me?" used up the question.
- Silence was never noticed. The interviewer waited out a question's whole time limit, question after question, to an empty room.
- A strong answer was never followed up. After every answer came one of a few fixed phrases.
- A weak skill was dropped after two weak answers, and a weak candidate's 30-minute interview was over after 12.5 minutes.
- When code was submitted early, the interview ended early too.
- A transcript that arrived late was taken for the answer to the next question.
- Without the model, the stand-in called an answer strong when it contained the right words, in any order.
- Nothing in code stopped a question about religion, family, health or current salary. The prompts asked the model not to.

## Decision

1. **What the candidate means is decided in code, before anything is graded** (`engine/intents.py`). Every request keeps the question open and gets a short, true reply: repeat, clarify, "can you hear me?", who are you, how long is left, a hint, a complaint, another language, a question about the job. A hint is a neutral nudge ("start with a small example") and never any content. "I don't know" is still an answer. Abuse gets one calm line; the second time it is flagged for a person. It never ends an interview.
2. **Stopping is asked once and never assumed.** "Would you like to stop the interview here?" keeps the question open. Yes ends it kindly, and the interrupted question isn't scored. No, or simply going on with the answer, carries on. Someone unwell is told the team will be in touch about another time.
3. **Every ending says why**, in `interviews.ended_reason`: `finished`, `time_up`, `candidate_ended`, `candidate_unwell`, `left_early`, `technical` or `abandoned`. It is set where the status changes, so no path can leave it out.
4. **Silence has steps, counted in seconds of real quiet.**

   | Quiet | What happens | Setting |
   |---|---|---|
   | 12 s | "Take your time. Would you like me to repeat the question?" | `HV_SILENCE_NUDGE` |
   | 30 s | The question again | `HV_SILENCE_REPEAT` |
   | 60 s | "Please check that your microphone is on and not muted", said and shown | `HV_SILENCE_MICROPHONE` |
   | 90 s | Closed as not answered; the next question | `HV_SILENCE_GIVE_UP` |
   | 90 s on the second question in a row, and 60 s more | It ends as `technical`, and the interview's history says nothing was heard | `HV_SILENCE_PAUSE` |

   - Quiet counts from the end of the interviewer's words. It doesn't count while anybody speaks, while we work out a reply, while the candidate is away, or while they write code. "I need a moment" adds 60 s to every step.
   - The engine decides (`engine/silence.py`), so a test walks the steps with a fake clock. The agent only measures (`QuietClock`, driven by `interview_agent/quiet.py`).
   - A sound that goes on for 20 s without a word counts as quiet: it is a fan, or a microphone nobody can be understood through.
5. **One guard for personal topics, on everything that is spoken** (`protected_topics.py`): religion, caste, marriage, children, pregnancy, age, health, gender, ethnicity, nationality, politics, union membership, criminal record and current salary. It covers the model's questions, the recruiter's own and their follow-up rules, the FAQ's answers and our own phrases. A question that fails is withheld with an event, and the next one is asked. Screening's guard uses the same words. The tests hold over 80 sentences it must refuse and over 75 technical ones it must let through ("kill the child process", "a parent class").
6. **Follow-ups go deeper as well as back.** A recruiter's rule comes first. Without one, at most every second full answer to a medium or hard question gets one deeper question (why, the trade-off, a failure, ten times the load) about something the candidate named. It is asked only when there is time, and never about another question's subject.
7. **The next question leans towards what was just said.** Among the questions that fit the skill and the level, the one that shares most with the last answer goes first. It is a preference: level, coverage and order come before it. The event `question.chosen` records the shared words.
8. **Between questions the words vary and never judge.** They can name what the candidate mentioned, but only a term from a list we own (the interview's skills, its questions' concepts, everyday engineering words), so nothing private, rude or mis-heard is ever repeated. The same phrase never comes twice running.
9. **A skill gets an easier question before it is left, and is come back to while there is time.** Required skills with fewer than three answers come first. An interview lasts its full length whoever is answering (owner, 2026-11-16). Time left after code is submitted goes back to the skills in the same way, keeping the closing questions' time.
10. **Questions about the job are answered from the company's FAQ, matched by meaning.** Anything else is kept in `candidate_questions` for the hiring team, and the candidate is told so.
11. **Late words join the answer they belong to.** The agent notes when each transcript was spoken, from the recogniser's own positions in the audio. Words from before the open question could be answered are added to the earlier answer, flagged `late_transcript`, and the evaluation judges the whole. The open question stays open; if the late words talked over it, it is asked again. A time nobody can vouch for never moves an answer.
12. **Without the model, the judge is cautious and says so.** It reads meaning and structure, not only words. A list of keywords is weak, nothing scores above 0.75, and strong needs an explanation. Each such answer is marked `source: heuristic` and `rough`, and the evaluation judges it again. After three failures in a row the model is left alone for a minute, so nobody waits for it; `ai.unavailable` and `ai.recovered` are recorded.
13. **Possible AI-written or read-out answers are shown to a person, with the reasons.** Strong signs: wording an AI tool uses about itself, the same answer as before, or as another candidate's. Weak signs: written phrasing, a long silence then a fluent answer, a very even pace, the window left or text pasted meanwhile. One strong sign, or two weak ones, put `integrity_review` on the answer. One weak sign is only a note beside it. No score changes.

### What a second check of the phrases changed

The first version passed its own tests, and still misread half of a fresh list of everyday phrases. Two lists written without looking at the patterns (230 phrases) are now part of `test_intents.py`.

- **"I can't hear you", "I have no clue", "Can we reschedule this?"** and about fifty more were judged as answers. They are requests now.
- **Honest answers were taken for an attack.** Words like "give me the result", "new instructions", "you are now at the root" or "system prompt" counted as manipulation anywhere in an answer. Such an answer was left unscored, the second one closed the question, and the interview carried a flag. An order to the interviewer now has to open a sentence or name its own rules, and the answer analysis, which reads the whole meaning, still reports an attack the words miss.
- **"How did I do?" is not an attack.** It is a new intent, `feedback`: refused kindly, the question stays open, and nothing is flagged.
- **Caste asked by category** ("Are you SC or ST?", "general or OBC?", "any reservation?") got past the guard for personal topics. It is refused now, with siblings and parents, blood group, food and drink.

## The interview before and after

The same synthetic candidates, 75 seconds an answer, on the engine with a fake clock and no model: a prepared plan of questions in four skills. The two values are before → after.

| Minutes | Candidate | Main questions | Follow-ups | Deeper | Fewest per skill | Minutes used | How it ended |
|---|---|---|---|---|---|---|---|
| 20 | strong | 12 → 8 | 0 → 4 | 0 → 4 | 3 → 2 | 17.5 → 17.5 | finished |
| 20 | partial | 6 → 6 | 6 → 6 | 0 → 0 | 1 → 1 | 17.5 → 17.5 | finished |
| 20 | weak | 8 → 8 | 4 → 4 | 0 → 0 | 1 → 2 | 17.5 → 17.5 | finished |
| 20 | mixed | 8 → 7 | 4 → 5 | 0 → 1 | 2 → 1 | 17.5 → 17.5 | finished |
| 20 | silent | 0 → 1 | 0 → 0 | – | 0 → 0 | 20.0 → 4.0 | time_up → technical |
| 30 | strong | 20 → 15 | 0 → 5 | 0 → 5 | 5 → 3 | 27.5 → 27.5 | finished |
| 30 | partial | 10 → 10 | 10 → 10 | 0 → 0 | 2 → 2 | 27.5 → 27.5 | finished |
| 30 | weak | 4 → 16 | 4 → 4 | 0 → 0 | 1 → 4 | **12.5 → 27.5** | finished |
| 30 | mixed | 13 → 11 | 7 → 9 | 0 → 2 | 3 → 2 | 27.5 → 27.5 | finished |
| 30 | silent | 0 → 1 | 0 → 0 | – | 0 → 0 | 30.0 → 4.0 | time_up → technical |
| 45 | strong | 32 → 27 | 0 → 5 | 0 → 5 | 8 → 6 | 42.5 → 42.5 | finished |
| 45 | partial | 16 → 16 | 16 → 16 | 0 → 0 | 4 → 4 | 42.5 → 42.5 | finished |
| 45 | weak | 4 → 28 | 4 → 4 | 0 → 0 | 1 → 7 | **12.5 → 42.5** | finished |
| 45 | mixed | 21 → 18 | 11 → 14 | 0 → 3 | 5 → 4 | 42.5 → 42.5 | finished |
| 45 | silent | 0 → 1 | 0 → 0 | – | 0 → 0 | 45.0 → 4.0 | time_up → technical |
| 60 | strong | 44 → 39 | 0 → 5 | 0 → 5 | 11 → 9 | 57.5 → 57.5 | finished |
| 60 | partial | 22 → 22 | 22 → 22 | 0 → 0 | 5 → 5 | 57.5 → 57.5 | finished |
| 60 | weak | 4 → 40 | 4 → 4 | 0 → 0 | 1 → 10 | **12.5 → 57.5** | finished |
| 60 | mixed | 29 → 26 | 15 → 18 | 0 → 3 | 7 → 6 | 57.5 → 57.5 | finished |
| 60 | silent | 0 → 1 | 0 → 0 | – | 0 → 0 | over 50 → 4.0 | (still open) → technical |

No question was asked twice in any of them. The silent candidate's one main question is the second that was lost; the first is the introduction.

A coding question of 15 minutes, submitted after 75 seconds by the partial candidate, with 60 questions in two skills to draw on:

| Minutes | Main questions | Asked after the code | Minutes used |
|---|---|---|---|
| 30 | 4 → 10 | 0 → 11 | 13.8 → 27.5 |
| 45 | 10 → 16 | 0 → 11 | 28.8 → 42.5 |
| 60 | 16 → 22 | 0 → 11 | 43.8 → 57.5 |

## Alternatives rejected

- **Asking a model what the candidate meant.** It would add a second to every turn, and a stop request could be missed whenever the provider is slow. Rules are instant, testable, and err towards "it's an answer". The cost is that an unusual way of asking may be missed; the candidate can say it again, and the app has an End button.
- **Ending at the first "I want to stop".** Recognition makes mistakes, and an interview can only be taken once.
- **Repeating the candidate's own words back.** It sounds more natural, and would one day repeat something private or mis-heard.
- **A deeper question after every strong answer.** The interview would cover half as much and feel like an interrogation.
- **Lowering a score for a suspicious answer.** Each sign has an innocent explanation. A person decides.

## Consequences

- A strong candidate gets fewer main questions (15 instead of 20 in half an hour) in exchange for questions about their own answers.
- A weak candidate's interview is longer than before, with easier questions. That is fairer, and costs more speech and model time.
- The timings were set on paper. They need tuning with real voices in a live run: which pauses feel patient, and which feel like a prompt too soon.
- Transcript times come from the recogniser and are out by its own delay, always towards "later". A tail that begins within that margin of the next question stays with the next question.
- The follow-up prompt `interview-deeper-v1` is new. It runs on the same route, under the same purpose, as `interview.follow_up`.
- The simulator's silent candidate now goes through these steps and ends early as `technical`.
