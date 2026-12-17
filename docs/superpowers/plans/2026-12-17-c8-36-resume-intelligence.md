# C8-36: resume intelligence

The second of seven parts of the screening redesign. The master plan is `C:\Users\devar\.claude\plans\review-the-complete-prd-async-pnueli.md`, and the ADR is ADR-0094.

**Goal:** turn each resume into structured, evidence-backed facts that every job can match against:

- what the candidate did in each job and project;
- how many months of professional experience they have, with any uncertainty kept;
- where each skill was used: in a job, an internship, a project, or only listed.

The same normalised taxonomy is used for jobs and resumes, and it can be grown from ESCO.

Screening keeps running v1 until C8-38 and C8-39. This part only computes and stores.

## Steps (TDD: each test written failing first)

1. **Taxonomy v2.**
   - **Curated list:**
     - `jobs/data/skills.yaml` grows to about 700 skills, keeping the same `[name, category, [aliases]]` rows, so migration 0009 still seeds from it.
     - `spring` moves from Spring Boot to a new Spring Framework, and `java script` becomes a JavaScript alias.
     - REST gains the owner's synonyms ("RESTful web services", "REST API development").
   - **New `jobs/data/skill_relations.yaml`:**
     - `implies`: evidence of one is weak evidence of the other;
     - `related`: an overlap or a fork;
     - `broader`: one is a kind of the other;
     - `ambiguous_terms`:
       - **letter terms** (C, R, Go) count in prose only within a list;
       - **word terms** (Spring, Swift, Excel, …) count only capitalised and not at the start of a sentence, or within a list;
       - **case terms** (REST, SAS, SOAP) count only as written.

     The competitors the owner named (Java/JavaScript, React/Angular, PostgreSQL/MongoDB, AWS/Azure) are never related.
   - **Migration 0038:**
     - `skills` gains `source` (curated or esco) and `esco_uri`;
     - new global `skill_relations` (`skill_id`, `related_id`, `kind`, `source`; SELECT only for the app);
     - the curated skills, aliases (moved where the YAML moved them) and relations are synced from the files;
     - downgrade drops the new columns and table (the data sync isn't reversed).
   - **`taxonomy.resolve_skills`:**
     - resolution order: curated name, curated alias, ESCO label, ESCO alternative label;
     - a version suffix is dropped only when the exact spelling isn't known ("Java 17" becomes Java; "ISO 27001" stays).
   - **`taxonomy.relations()`** reads the relations.
   - **Tests:**
     - YAML integrity: no name or alias used twice, every relation and term names a known skill;
     - the false friends are never related;
     - resolution order;
     - versions;
     - the sync;
     - migration down and up.
2. **ESCO import.**
   - `jobs/esco.py` parses the ESCO CSV package (a zip or a folder):
     - `skills_<lang>.csv`: `conceptUri`, `skillType`, `preferredLabel`, `altLabels` separated by new lines;
     - `skillSkillRelations*.csv`;
     - `broaderRelationsSkillPillar*.csv`.

     The headers are checked, and a mismatch is refused with the columns it lacks.
   - **Import:**
     - **Into which skill:** a concept whose label or alternative label is a curated spelling attaches to that curated skill (its `esco_uri`); the others are inserted with `source='esco'`.
     - **Aliases:** alternative labels become aliases unless the spelling is already taken.
     - **Relations:** essential and optional relations become `related`; the broader skill pillar becomes `broader`.
     - **Re-running:** the import is idempotent.
   - **CLI:** `uv run hv taxonomy import-esco <path>` runs on the admin connection, as migrations do.
   - **Attribution:** "This service uses the ESCO classification of the European Commission" (Decision 2011/833/EU), shown by `hv licenses` and in the docs.
   - **Tests:** an ESCO-shaped fixture (parse, import, re-import, a curated spelling attached rather than duplicated, bad headers refused).
3. **Resume parse v2** (`documents/resume.py`, `resume-parse-v2`), still one call (owner).
   - **Positions gain:** `employment_type`, `location`, quoted `responsibilities` and `achievements`, and `technologies` with `technologies_quote`.
   - **Projects gain:** `context` (professional, academic or personal), `role`, `start` and `end`, and `technologies` with `technologies_quote`.
   - **Education gains** `level` and `status`.
   - **Single fields** may list `alternatives` (ambiguous).
   - **Checks:**
     - quotes as v1;
     - a technology counts only when it's in the position's or project's verified quotes;
     - `field_status` gives found, not_found or ambiguous for each single field;
     - `warnings` say what was dropped and why.

     v1 answers still validate.
4. **Intelligence** (`candidates/intelligence.py`, version 1), deterministic and with no AI.
   - **Dates:** `parse_month` handles `YYYY-MM`, `MM/YYYY`, "Mar 2019", "March 2019", `YYYY`, and "Present" or "Current" as of the upload date. A year alone covers the whole year.
   - **Experience in months:**
     - each position's interval, an estimate with a minimum and a maximum;
     - professional work is merged without double-counting overlaps; internships and projects are kept apart;
     - total, current tenure, first and last month;
     - gaps of 6 months or more, for information;
     - positions with an unknown duration are flagged.
   - **Skill evidence index:** for each canonical skill, its occurrences.
     - **Each occurrence:** its level (professional, internship, project or mentioned), source, index, section, page and quote.
     - **Per skill:** the best level, the months from merged professional intervals, and when it was last used.
     - **Taken from:** the technologies lists (resolved, ESCO included), the resume's skills list, and a prose scan of duties, achievements, projects and the summary against the curated vocabulary, with the ambiguity rules applied.
   - **Stored** in `Document.extraction["intelligence"]` (with its version and `as_of`), computed in `_save_resume` and again for a reused copy. `Resume.intelligence` exposes it.
   - **Tests:** the dates table, overlaps, ongoing work, internships, uncertainty, gaps, unknowns, evidence levels, disambiguation, versions in prose.
5. **Evaluation.**
   - **`hv synth-resumes`:** positions gain an employment type and technologies in their bullets, and the truth records them.
   - **`hv eval-resumes`:** scores position dates, employment type, technologies (precision and recall) and the error in experience months.
6. **Docs:** ADR-0094, the runbook (the ESCO import), the STATUS row C8-36, PENDING item 36.
