# Product

<!-- impeccable:product-schema 1 -->

The source of truth for every requirement is `AI_Recruitment_Platform_Complete_PRD.md` at the repository root. This file records only what design work on the recruiter and admin web app needs, as the product owner confirmed it on 2026-12-05.

## Platform

web

The recruiter web app is built with Next.js, React 19, Tailwind 4 and the `@hirevion/ui` tokens. It is used in desktop browsers, from 1024 px up.

## Users

- **Recruiters:** in-house recruiters, agency recruiters, and hiring managers. Each runs a few jobs, often with hundreds or thousands of resumes, and comes back several times a day to move them along. A recruiter sees only their own jobs.
- **The organisation's admin:** sees every recruiter's work and manages recruiters.

## Product Purpose

Hirevion turns a job description and a pile of resumes into decided interviews:
1. upload the job;
2. upload its resumes;
3. rank as many as needed;
4. schedule AI interviews for the chosen ones;
5. read each interview's evaluation;
6. select or reject.

**Success:** for every job, a recruiter can see at a glance how many resumes there are, how many are ranked, who is scheduled, who has finished, who is selected, and what to do next.

## Positioning

The interview is run by an AI interviewer on the candidate's laptop, monitored by a second camera (the candidate's phone). The recruiter receives the following, without sitting in the interview:
- the full conversation;
- the scores with their evidence;
- the integrity record: background apps, and look-away moments captured as screen, main camera and side camera pictures.

## Operating Context

- **A job:** created by uploading its description file in any common format. Its resumes are uploaded into it, singly, in bulk or as a ZIP, and belong to that job only.
- **Ranking:** an AI screening. The recruiter chooses how many of the unranked resumes to rank.
- **Scheduling:** selected candidates get an email with the interview link and their sign-in details.
- **The job's tabs:** Job Description, Resumes, Ranking, Interviews, Evaluation.
- **App-wide pages:** Interviews (stats and each job's candidates), Evaluation (one candidate's interview: summary, conversation, proctoring, code), and, for the admin only, Recruiters.

## Capabilities and Constraints

- **Server:** Python services behind `/api/v1`, with RFC 9457 errors and permission checks on every route. The web app never decides access on its own.
- **Recordings:** they need ffmpeg on the server to be assembled. Until then only the conversation audio plays.
- **Owner's scope (2026-12-05):** the web app shows only the pages above. The older pages were removed (their server APIs remain).

## Brand Commitments

- **Product name:** Hirevion.
- **Owner's direction (binding, 2026-12-05):** "professional ui/ux and apple design". The current look was judged "very basic" and is not to be kept.

## Evidence on Hand

- **Data:** synthetic jobs, resumes and interviews only.
- **Not provided:** no customer logos, testimonials or photography, and none may be invented.

## Product Principles

- The job is the home of the work: resumes, ranking, interviews and evaluations live inside it and never mix with another job's.
- State before detail: every list says where things stand (counts, status, next step) before it shows rows.
- Decisions are deliberate and recorded: selecting or rejecting asks for a reason, and it is audited.
- Fair and private: a recruiter sees only their own jobs; window titles and other incidental personal data stay out of the proctoring record.

## Accessibility & Inclusion

- **WCAG 2.2 AA:** keyboard operation, visible focus, contrast on light and dark themes.
- **Status is never colour alone.**
- **System preferences:** honour `prefers-reduced-motion` and `prefers-reduced-transparency`.
