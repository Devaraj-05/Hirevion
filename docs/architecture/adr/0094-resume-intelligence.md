# ADR-0094: Resume intelligence

- **Status:** Accepted (C8-36)
- **Date:** 2026-12-17
- **Part of:** the screening redesign (owner request of 2026-12-10), part 2 of 7, after [ADR-0093](0093-job-criteria-profile.md).
- **Amends:** ADR-0015. The resume parse goes to v2, and the skills taxonomy gains relations, sources and an ESCO import.
- **Plan:** `docs/superpowers/plans/2026-12-17-c8-36-resume-intelligence.md`.

## Context

Evidence-based screening has to know where a skill was used and for how long. That isn't enough to know it's on the page. The v1 parse had problems:

- **Jobs:** each held only a company, a title and dates. Nothing said what the person did, which technologies they used, or whether it was an internship.
- **Experience:** one AI-stated number. Overlaps, internships and year-only dates were invisible.
- **Taxonomy:** 207 skills with aliases, and no notion of related skills. Short spellings such as "C", "Go", "REST" and "Spring" were matched like any word.

Two owner decisions of 2026-12-10 apply:

- grow the curated list and import ESCO beneath it;
- keep one, richer parse call.

## Decision

### Taxonomy v2 (migration 0038)

- **The curated list:**
  - `skills.yaml` has 696 skills.
  - `spring` moves to a new Spring Framework.
  - REST gains the owner's synonyms.
- **`skill_relations.yaml`** holds:
  - `implies`: Next.js → React, Spring Boot → Java;
  - `related`: MySQL / MariaDB, Redis / Valkey;
  - `broader`: Kubernetes is a kind of container orchestration.

  None of these is a match. Screening will credit each apart and weakly. Competitors are never joined: Java and JavaScript, React and Angular, PostgreSQL and MongoDB, AWS and Azure.
- **Ambiguity rules** (also in `skill_relations.yaml`) cover the spellings that are also ordinary words:
  - **letter terms** (C, R, Go, sh) count in prose only in a list next to another skill;
  - **word terms** (Spring, Swift, Excel, Oracle, …) count only written as listed and not opening a sentence, or in a list;
  - **case terms** (REST, SAS, UI, ML, …) count only written exactly so.
- **The database:**
  - `skills` gains `source` (curated or esco), `esco_uri` and `position` (its place in `skills.yaml`);
  - `skill_aliases` gains `source`;
  - new `skill_relations` (skill, related skill, kind, source), which the app role can only read.
  - The migration syncs the curated skills, aliases and relations from the files. Rows from ESCO are never touched.
- **Resolution order:** a curated name, a curated alias, an ESCO label, an ESCO alternative label, then the name as written.
- **Suggestions** (`GET /api/v1/skills`): the exact spelling first, then names or aliases starting with the text, then the closest by trigram. Among the prefix matches, curated skills come first, in file order. The original, common skills lead the file, so "kube" suggests Kubernetes before Kubeflow.
  - A name with a version ("Python 3.11", "Angular 14", "Java8") resolves to the skill when the full spelling isn't known.

### ESCO (`hv taxonomy import-esco`)

- **Licence:** ESCO is free to reuse under Decision 2011/833/EU, with attribution; a modified version must say so. The notice and what is modified are in `docs/legal/data-sources.md`. `hv licenses` and every import print the notice.
- **Import:**
  - The command reads the CSV package (ZIP or folder): released skills, preferred and alternative labels, skill-to-skill relations, and the skill hierarchy.
  - The column names are checked, and a package without them is refused, naming what's missing.
  - An ESCO concept is attached to a curated skill when its label is a curated spelling, or when one of its alternative labels is, and its label contains that spelling as whole words. Its URI is stored and nothing is added. The rest are added as `source = 'esco'`.
  - A curated spelling is never taken over.
  - The import runs on the admin connection, as migrations do. Running it again adds nothing.
- **Data:** the repository holds no ESCO data, only a made-up fixture in its shape. The package is downloaded by hand.

### Resume parse v2 (`resume-parse-v2`, still one call)

- **Jobs gain:**
  - an employment type (full-time, part-time, contract, internship, freelance);
  - a location;
  - responsibilities and achievements, each with its quote;
  - the technologies the job's own lines name, and the line that lists them.
- **Projects gain** a context (professional, academic, personal), a role, dates and technologies.
- **Education gains** a level (secondary to doctorate) and a status (completed or ongoing).
- **Single fields** (name, email, phone, location, summary) may list up to three alternatives. `field_status` says whether each was found, not found or ambiguous; an alternative is kept only if the resume contains it.
- **Checks:**
  - Every nested item is quote-checked like a top-level one.
  - A technology counts only when the job's or project's verified lines name it as a whole word, so "Java" isn't named by "JavaScript".
  - Whatever is left out is counted and listed in `warnings`, with the field, the reason (`quote-not-found`, `contact-not-in-text`, `not-in-its-lines`) and what it was.
- **Compatibility:** v1 answers and stored v1 extractions still read.

### Intelligence (`candidates/intelligence.py`, version 1)

It is deterministic and uses no AI.

- **Dates:**
  - `YYYY-MM`, `MM/YYYY`, "Mar 2019", "March 2019", "Sept. 2019", "Mar '19", "Summer 2017", "Q3 2019", `YYYY`, and "Present" or "Current", which mean the upload month.
  - A year alone means any month of it, so it's uncertain.
- **Experience in months:**
  - Each job has an estimate, a least and a most. A year alone is taken at its middle, and "2019 – 2019" at the middle half of the year.
  - Professional work is merged, so overlaps count once. Internships are counted apart.
  - It also gives the current tenure, through promotions at the same company, and the first and last months.
  - Gaps of six months or more are listed only when certain, and never as a fault.
  - A job with no start, no end without being current, an end before its start, or a start after the upload has an unknown length. It is flagged and not counted.
- **Skill evidence:**
  - Each skill's occurrences: level (professional, internship, project, mentioned), source, index, field, quote, section and page.
  - Its best level, its months (its jobs' merged months) and `last_used`.
  - **Sources:**
    - the technologies each job and project lists, resolved through the taxonomy (ESCO included; unknown names kept as written);
    - the skills list;
    - a scan of each job's lines, each project's lines, the summary, achievements and certifications.

    The scan looks for the curated spellings: longest first, whole tokens (`[\w+#]`), with the ambiguity rules, and with a version glued on ("Python3", "C++17").
- **Storage:** `Document.extraction["intelligence"]`, with `version` and `as_of` (the upload date).
  - It's worked out when the resume is parsed, and again for a reused exact copy, whose "present" is its own upload.
  - `Resume.intelligence` exposes it. `resume_intelligence()` works it out for a resume parsed before C8-36, without saving it.
  - `intelligence` and `warnings` sit beside the profile, not in it, so the AI screening prompt doesn't grow.

### Evaluation

- **`hv synth-resumes`:**
  - 70% of jobs show months and 30% show years alone. Each job names the technologies it used.
  - 15% of jobs are contracts, and 30% of people have an internship.
  - All of it is drawn from a generator of its own, so the existing people and skills are unchanged.
- **`hv eval-resumes`** scores each job's dates, employment type and technologies, and the error in professional months. These are scored apart from the 14 ADR-0015 fields, so those targets keep their meaning.

## Consequences

- C8-37 (eligibility) and C8-38/39 (matching and scoring) read months, uncertainty and evidence levels instead of one AI number and a skills list.
- **No AI cost added:** the parse is still one call, and the intelligence is pure code.
- Prose can still mislead in rare cases (a colleague called Julia, "containers" for Docker). The word rules keep those cases few, and screening weighs a mention far below use in a job.
- ESCO is optional. Without it, the curated list and names kept as written still work.
