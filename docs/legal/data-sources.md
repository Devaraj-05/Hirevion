# Data sources

The reference data Hirevion uses, where it comes from, and the notice each one needs. Code dependencies are checked separately, by `uv run hv licenses`; that command also prints the notice below.

## The skills taxonomy

### Hirevion's curated list

- **Files:** `backend/core/src/hirevion_core/jobs/data/skills.yaml` (skills and their spellings) and `skill_relations.yaml` (relations between skills, and the spellings that are also ordinary words).
- **Origin:** written for Hirevion; no third-party data.
- **How it reaches the database:** migrations sync it (0009, then 0038, ADR-0094).

### ESCO (European Skills, Competences, Qualifications and Occupations)

- **What it is:** the European Commission's multilingual classification of skills and occupations: <https://esco.ec.europa.eu>.
- **Licence:** free reuse, commercial use included, under Commission Decision 2011/833/EU on the reuse of Commission documents. Its conditions include acknowledging the source and saying when a version has been modified. The Decision and ESCO's legal notice have the full terms; check them again before a production release.
- **The notice:**

  > This service uses the ESCO classification of the European Commission.

- **Where the notice appears:**
  - `uv run hv licenses`;
  - `uv run hv taxonomy import-esco`, after every import;
  - this page.
- **What Hirevion uses:** only the released skill concepts of the CSV package, with:
  - their preferred and alternative labels, in one language (English by default);
  - their skill-to-skill relations (essential and optional);
  - their skill hierarchy (`broaderRelationsSkillPillar`).

  Nothing is taken from ESCO's occupations or qualifications.
- **Modified, not as published:** the import layers ESCO under the curated list, so Hirevion's taxonomy is a modified version of ESCO. Specifically:
  - an ESCO concept whose label is a curated skill's spelling is attached to that skill (its URI is kept in `skills.esco_uri`) rather than added;
  - a curated spelling always wins: an ESCO label that is already a name or alias stays with its curated skill;
  - relations are recorded as `related` (ESCO's essential and optional) or `broader` (its hierarchy), and are marked `source = 'esco'`.
- **How it reaches the database:** by hand, once per ESCO release (see the runbook, "The skills taxonomy and ESCO"). The repository holds no ESCO data, only a small made-up test fixture in ESCO's file shape.

## Not used

- **O\*NET:** considered with ESCO in the 2026-12-10 screening redesign request. The owner chose ESCO, so nothing from O\*NET is used.
