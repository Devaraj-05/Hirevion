# ADR-0131: Measuring the screening on the organisation's own labelled resumes

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 30
- **Request:** the product owner, 2026-12-22: "first complete all the 68 partially implemented".
- **Adds to:** [ADR-0099](0099-screening-evaluation-calibration.md), whose labelled scenarios stay the check for changes of the code.
- **How to use it:** [docs/evals/labelled-resumes-guide.md](../../evals/labelled-resumes-guide.md).

## Context

- "How accurate is the screening?" had no answer about real people. The scenarios are written by us, start from a perfect parse, and were partly used to choose the thresholds.
- The project may not hold real resumes: development data is synthetic, and personal data doesn't go into git.

## Decision

- **A folder on the owner's computer** holds the resumes, the jobs and one sheet for each person who labels. `hv label-resumes` makes it, with an offline page that shows a resume beside its questions. The page loads nothing and sends nothing.
- **It says how the people agreed.** Without that text the evaluation doesn't start. A folder inside a repository that git doesn't ignore is refused.
- **The files take the real way:** the document pipeline, screening and ranking, in an organisation made for the run, with file storage in memory. That organisation and all its rows are deleted at the end, whether or not the run worked. The deletion checks that the organisation is one of its own.
- **People are compared with the tool one by one, and with each other.** A single "right answer" made from two opinions would hide that they differ, and how far two people agree is the most the tool can be asked for.
- **The report begins with qualified people the tool turned away.** The other direction costs a recruiter some minutes; this one costs a person the job, and nobody sees it.
- **Every share has its 95% range** (Wilson for shares, 2,000 repeated draws for kappa), and fewer than 30 resumes are called too few to conclude from.
- **A run without a real AI is called a trial,** in its title and in its first line.
- **No names in the report:** counts and shares only, and the labellers have numbers.

## Consequences

- The number itself still needs the owner: resumes of people who agreed, and two people's time. Until then there is no accuracy figure for real resumes, and none is claimed.
- With `--ai live` the resumes go to the configured AI vendor. The consent has to cover that.
- **Rejected:** uploading the set through the web app (the resumes would stay in the product, in backups and in its logs); one table with both people's labels merged; tuning the thresholds on such a set, which would make it useless as a check.
