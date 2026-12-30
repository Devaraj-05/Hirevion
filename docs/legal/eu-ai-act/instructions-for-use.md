# Instructions for use

For the organisation that hires with Hirevion (the deployer). Article 13 asks for these instructions, and Article 26 asks you to follow them. Reading time: about 20 minutes. The short version stands beside the scores in the product, under "How far to trust these scores".

**Provider and contact:** to be filled in before a release.

## What it is for, and what not

**For:** choosing whom to look at first among people who applied for a job, holding a first spoken interview, and reading its result with evidence.

**Not for:**

- rejecting or selecting anybody without a person who looked at the evidence;
- promotions, performance reviews, dismissals, or watching employees;
- people under 18;
- interviews in a language the product doesn't offer, or offers as a trial;
- finding out what somebody feels, what character they have, or whether they lie. The product doesn't do it, and doing it with other software at work is prohibited in the EU.

## What it can do, and how well

| Part | Trust it for | Don't trust it for |
|---|---|---|
| The ranking | Finding resumes that show what the job asks for, with the line that shows it | A few points' difference; skills somebody has and didn't write down |
| The interview's scores | A first view of what was said, with quotes | A verdict on its own; answers marked as badly heard |
| What was noticed | Knowing which moments to look at | Proof. It misses most phones, and takes some calculators and wallets for one |
| "Nothing noticed" | Nothing | Being sure that nobody helped |

**How accurate it is on real candidates has not been measured yet.** [What is known](technical-documentation.md#accuracy-and-its-measures) comes from invented people and stand-ins. Before you rely on it, measure it on your own: [labelled resumes](../../evals/labelled-resumes-guide.md) for the ranking, and two people who score interviews without the AI's scores (Evaluation, then Settings, Scoring checks).

**It works less well** when a resume is a scan or has an unusual layout, when a room is loud, dark or shared, on a weak connection, for accents the speech recognition knows less, and for people who wear reflecting glasses or have a squint (their eyes are then "not measured").

## Before you start

1. **Decide who oversees it** and has the right to go against it. Give them these pages. Write down who was trained.
2. **Check the job's criteria.** Use only what the job really needs. Don't ask for an age, a young team, a mother tongue, no career break or anything that stands for a protected fact. Each must-have shows how many people it turns away: look at it.
3. **Leave blind screening on.** It is the default.
4. **Do your data protection impact assessment** (GDPR, Article 35). These pages have what it needs: [the data](../../policies/privacy.md), [the risks](risk-register.md), [how long things are kept](../../policies/data-retention.md).
5. **Set how long logs are kept.** In the EU, at least six months: under Settings, Data retention, set *Proctoring events and evidence* to 183 days or more, unless your lawyer says that data protection law asks for less.
6. **Tell your works council or workers' representatives** if applicants are also employees (internal hiring), before you begin.
7. **Offer another way.** Decide who answers when somebody asks for an adjustment or for an interview with a person.
8. **Public bodies** also need a fundamental rights impact assessment and an entry in the EU database.

## What to tell candidates

You must tell people that a high-risk AI system is used on them (Article 26(11)). From the invitation on, Hirevion does it. **Not covered:** people whose resume is screened and who are never invited. Put this in the job advertisement, or where people apply:

> We use software with artificial intelligence (Hirevion) to compare applications with the requirements of this job, and to hold and score first interviews. A person reads the results and makes every decision. The software isn't told your name, age, sex, origin or other personal details when it compares your resume, and it doesn't judge emotions or how you speak. You can ask us how it was used in a decision about you, ask a person to look again, or ask for another way than the AI interview: *[your contact]*.

If you switch blind screening off, take out the half-sentence about personal details.

What the product tells candidates by itself:

| When | What | Where |
|---|---|---|
| Invitation email | It is an AI interview, what is recorded, a person decides | [the text](../../../backend/core/src/hirevion_core/mail/templates/en-IN/_interview_details.txt.j2) |
| Portal, "Notices" | How AI is used, what is collected, the six policies, how to ask for a person | [the page](../../../recruitment-platform/src/app/portal/notices/page.tsx) |
| App, before the start | Each kind of data with its purpose, and consent for each | [the text](../../../backend/core/src/hirevion_core/interview_session/packs/en-IN.json) |
| First sentence of the interview | "I'm the AI interviewer" | [the wording](../../../backend/core/src/hirevion_core/engine/phrasing.py) |

## While you use it

- **Open the evidence before you decide,** for everybody you reject and everybody you invite. Look at some people from the bottom of the list each time.
- **Form your own view first.** Ask a colleague to score blind for important or close cases.
- **Give a real reason.** It is kept, and it is what you will explain to the candidate.
- **Look at the picture or recording** before an event counts. Dismiss it when it was nothing.
- **Never use one reason for a hundred people** without having looked at them.
- **Read feedback** before you release it to a candidate.

## When somebody asks why

A person who was affected by a decision can ask what part the AI had and what the main reasons were (Article 86). Answer with:

1. what the AI did: which criteria, which score, which version (the report's Details);
2. the evidence it quoted;
3. who decided, when, and the reason they gave (the history);
4. how to have it looked at again, and by whom.

Requests from the portal arrive under Requests. Answer within 30 days.

## When something seems wrong

Stop using it for that job, keep everything as it is, and tell Hirevion at once. Examples: a group of people is rejected much more often, scores that make no sense, a question that should never have been asked, somebody rejected by mistake. [What happens then](monitoring-and-incidents.md#serious-incidents).

## Upkeep

- **Updates:** the server is updated by Hirevion; the candidate's app updates itself. Changes that affect scores are announced with what changed and how it was checked.
- **Every quarter:** compare 20 blind decisions with the scores, look at the share of decisions against the ranking, and read what candidates complained about.
- **Every year, and after a big change:** [look for bias](bias-examination.md).
- **Logs:** [where they are and how to get them](logs.md).
