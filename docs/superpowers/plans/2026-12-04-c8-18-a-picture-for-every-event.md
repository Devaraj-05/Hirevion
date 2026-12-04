# C8-18 A picture for every proctoring event: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every proctoring event raised at WARNING or CRITICAL asks the desktop for one picture: the webcam for the candidate and the room, the screen for the computer. Requests are limited to one per event name every 30 s and 120 per interview.

**Architecture:**
- **The rule:** two pure functions in `proctoring/evidence.py`.
  - `capture_for(source)` picks the picture.
  - `snapshot_wanted(settings, state, event=, severity=, source=, now=)` applies the switch, the minimum severity, the cooldown and the cap.
- **Where it runs:** `request_snapshots` uses them, and `store.plan_followups` calls it for every raised event, not only CRITICAL ones.
- **Unchanged:** the heartbeat delivery, the upload and the review.

**Spec:** `docs/superpowers/specs/2026-12-04-c8-18-evidence-and-reports-design.md`, Part 1.

## Global Constraints

- **Policy:** keys `evidence.snapshots.{enabled, min_severity, cooldown_seconds, max}`. Missing keys take the defaults `true`, `WARNING`, `30` and `120`, so existing snapshots change behaviour as decided.
- **Captures:** `camera` and `audio` → `camera`; `native`, `screen` and `editor` → `screen`; `third_eye` and `interview` → none.
- **Tests and checks:** TDD; `uv run pytest -x -q` on the touched tests; ruff and mypy clean.
- **Commits:** as Devaraj-05, no attribution, never `--no-verify`.

## Tasks

1. **The rule (`tests/proctoring/test_snapshot_rule.py`, pure):**
   - looking away (camera, WARNING) → `camera`;
   - a focus change (native, WARNING) → `screen`;
   - another voice (audio, WARNING) → `camera`;
   - INFO → none;
   - third eye → none, and interview → none;
   - the same event inside 30 s → none, after 30 s → again;
   - another event name inside 30 s → yes;
   - the cap reached → none;
   - `enabled: false` → none;
   - `min_severity: CRITICAL` → a warning gets none.
2. **Wiring (`proctoring/evidence.py`, `proctoring/store.py`):**
   - `request_snapshots` asks for the one capture.
   - The session's `nudges` state keeps `snapshots` (the count) and `snapshot_last` (event name → ISO time).
   - `plan_followups` calls it for any raised event.
   - The API test `test_a_critical_event_asks_the_desktop_for_snapshots_taken_at_the_time` is updated to the new rule: a minimised window (a warning) asks for a screen picture, and a phone asks for a camera picture.
3. **Records:**
   - ADR-0075 (amends ADR-0048's "a CRITICAL event");
   - STATUS;
   - PENDING C8 items 18 (done) and 19 (open);
   - commit, push and fast-forward main.
