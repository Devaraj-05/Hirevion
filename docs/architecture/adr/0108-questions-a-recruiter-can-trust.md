# ADR-0108: Questions a recruiter can trust: a quality gate, a review before the interview, and the organisation's coding rules

- **Status:** Accepted (C9); amends [ADR-0050](0050-prepared-distinct-interview-questions.md) (the plan is no longer read-only, and its checks are stricter), [ADR-0051](0051-coding-decided-at-scheduling.md) (who decides the languages and the weight) and [ADR-0017](0017-interview-configuration.md) (the interview defaults)
- **Date:** 2026-12-22
- **Sub-project:** C9 (the product audit of 2026-12-22: Q1, Q8, Q9, Q11, Q12's starter code, Q53, Q64 and Q77)

## Context

What the audit found about the questions:

- The AI's questions reached a candidate with nobody and almost nothing between them. The checks were about repeats and quotes, not about whether a question can be asked: two questions in one, a yes-or-no question, trivia, or a wrong level went through. Nothing measured how good they were.
- A recruiter could read the plan but change nothing in it.
- The follow-up rules of a library question were lost on the way into the plan, and the AI's questions had none, so a strong answer never got a deeper question.
- The coding question ignored the resume. It came in four languages, and could offer Python for a SQL query. The AI wrote each language's starter code by itself, so two languages could describe different tasks.
- An organisation couldn't say which coding languages it uses, and nobody could say how much coding counts.

## Decision

### The quality gate (`interviews/quality.py`)

1. **Rules first.** Plain code refuses a question that asks two things, doesn't end as a question, is under 8 or over 45 spoken words, names another skill of the interview and not its own, can be answered with yes or no, asks for trivia, says what a strong answer should say, touches a protected topic (the engine's shared guard), asks for confidential information, leads or judges, or can't be read aloud.
2. **Then one critic call** for everything written in that round, with a strict schema (`question-critic-v1`), for what rules can't see: the wrong level, a second task hidden in one sentence, wording that needs the page in front of you.
3. **Refused questions are asked for again**, with the reasons, at most twice (once in a running interview, where the candidate waits). They are logged and counted by reason (`hv.questions.rejected`). When the budget is spent, the plan is shorter; a required skill with nothing left gets the one general question it already had.
4. **A critic that can't be reached never costs an interview its questions.** They are kept on the rules alone, and each plan item says which checks it passed (`checked`: `full` or `rules`).
5. The coding question passes the statement guard and the rules for protected and confidential things, not the critic: it is read, not heard, and most of the critic's list is about hearing.

### Follow-ups survive the plan

- A plan item keeps `follow_up_rules`: the library's and the pinned question's as written, and for an AI question one for a strong, a partial and a weak answer, written with it and passed through the same guards. One that fails is dropped; the question stays.
- Plans stored before this have no rules and still load.

### The coding question

- **Languages:** Java, C#, C++ and Go join Python, JavaScript, TypeScript and SQL. A question is offered only in languages that suit it: a query in SQL, a Spring Boot method in Java.
- **Starter code** is written by our code (`coding/starters.py`) from one signature the AI gives, so every language gets the same task and a skeleton that compiles.
- **The resume may choose the setting, nothing else.** The writer sees at most three skills and projects that the job asks for or that the taxonomy puts next to it, without names, contacts, employers or schools. The level is the recruiter's. A task that names a person or an employer is refused and written once more from the job alone. `source_ref` says `jd` or `jd+resume` and what was borrowed.

### The organisation's rules (interview defaults, `admin.organization.manage`, audited)

- `allowed_coding_languages`: a template or a schedule with another language is refused (`coding-language-not-allowed`), naming the ones that are allowed. A stored template keeps working until someone edits it.
- `coding.weight`, 0 to 50: how much of the interview's score coding takes. The recruiter's choice when scheduling wins, then the template's, then the organisation's, then 0. It is pinned in the interview's policy, so a later change doesn't touch an interview already scheduled.
- `plan_approval`, off by default: see below.

### A recruiter's review (`/interviews/{id}/question-plan`)

- **Who and when:** people who may schedule that job, until the interview starts.
- **What:** read every question with its source, skill, level and reason; reword, replace (a new one from the AI, or one from the library), remove, add, put a skill's questions in order, approve.
- **Optimistic:** each change names the plan version it was made against, and is refused if the plan moved on. AI calls run before the plan is locked.
- **Advice, not a veto:** a person's wording goes through the same gate and the duplicate check, and they are told what it found. Only a protected topic is refused. A question reworded beyond recognition loses the old one's expected points and follow-ups, and the reviewer is asked for new ones.
- **The last question of a required skill, and the coding question, can't be removed,** only replaced. A removed or replaced question is never written again for that interview.
- **Recorded:** each change is kept on the plan with the question before and after, and in the audit chain (`interview_questions.*`, `interview.questions.approved`).
- **Approval belongs to a version.** A later change shows as "changed since it was approved".
- **With `plan_approval` on,** the first invitation waits (the history says `invitation.held`) and goes out when someone approves. It is the invitation that waits: a candidate who has one is never stopped at the door, and starting an interview never looks at approval.

### Measuring it (`hv eval-questions`)

- **A labelled set** of 109 questions: 50 fit to ask, several of them close to a rule's wording, and 59 that break one rule each, marked by whether a rule or only a reader can see it.
- **A sample:** plans for six invented jobs with two resumes each, by the code the worker runs, without a database. It reports the share that passed, reasons for refusal, coverage of required skills at each level, look-alikes by a measure of its own, spoken length, follow-ups, coding questions and anything private.
- **Two people:** a rating sheet each, the same questions in another order; `--ratings` reads them back and reports the scores and the agreement.
- On the mock profile the critic is "not measured" and the report says that no model took part. `--live` uses the configured vendors.

## Consequences

- A plan costs one critic call a round more, and a round for refused questions. A top-up in a running interview asks once more at most.
- The rules can refuse a good question they misread; it is replaced, and the counter by reason shows a rule that is too eager. They read English only.
- A recruiter's question is stored with the source `generated` and `source_ref.from = "recruiter"`, because the stored sources are a fixed list and this wave has one migration. The API shows it as `recruiter`; anything that reads the table directly must look at `source_ref`.
- The order a recruiter sets is the order within a skill and level the engine prefers. The engine still adapts: it may skip questions, or move to another level.
- **What isn't known yet:**
  - The rules' perfect score on the labelled set only shows that nothing broke: the same author wrote both.
  - No live run and no human ratings exist yet, so nothing here says how good a model's questions are. The critic's and the sample's thresholds are starting points until then.
