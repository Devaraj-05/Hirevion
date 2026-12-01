# ADR-0057: The proctoring policy editor and the platform's app catalogue

- **Status:** Accepted
- **Date:** 2026-12-01
- **Sub-project:** D5-2 (SP-22: administration and governance)
- **Request:** the product owner, 2026-11-26: "implement D5".

## Context

- **What master plan §6.18 asks for:**
  - a proctoring policy editor: presets (Off, Basic, Standard, Strict), per-event thresholds and severities, blocked and allowed apps and categories, and accommodation rules;
  - for the super admin, the platform-maintained app category catalogue.
- **What PRD §64 asks:** severities configurable by the organisation.
- **What exists:**
  - The engine already took per-interview `overrides` (from the template's snapshot) on top of the platform's defaults (`proctoring.policy.base_policy`).
  - The `app_categories` and `app_rules` tables exist (SP-11, SP-14).
  - Organisations could write their own rules under row-level security, but nothing in the product did, and nobody could write the global catalogue.

## Decision

- **The organisation's policy** lives in `organization_settings.proctoring`:
  - **What it holds:** overrides of per-event duration tiers or a fixed severity, escalation, gaze corroboration and nudges, plus the accommodations candidates may ask for.
  - **Validation:** known events only; real severities; a warning never after critical; an event has tiers or a fixed severity, not both; numbers in range.
  - **Where it applies:** `build_policy` merges it under the interview's own overrides, and the session pins the result when it opens. A change applies to interviews whose proctoring starts after it.
  - **Audit:** `proctoring.policy_changed`, with the values before and after.
- **Accommodation rules:** a candidate's request for a kind the organisation doesn't offer is refused (`accommodation-not-offered`). A recruiter still approves each request (SP-08). All kinds are offered until the organisation changes it.
- **Presets:** shown read-only with the checks each level runs. Each interview template picks its level (SP-06).
- **App rules** (`/organization/app-rules`, `admin.proctoring.manage`):
  - An organisation adds, switches off and removes its own rules. The platform's rules are shown and can't be changed there.
  - A blocking rule never matches by name alone (PRD §61): the form asks for a second condition, the API refuses it (`name-alone`), and the database constraint still holds.
  - Every change is audited.
- **The catalogue** (`/platform/app-categories`, `/platform/app-rules`, `platform.app_catalog.manage`):
  - **Who writes it:** only the platform, in its own tenant. Migration 0027 enables row-level security on `app_categories` (everyone reads; only the platform tenant inserts and updates), and adds policies so the platform tenant writes global rules (`organization_id IS NULL`).
  - **What organisations see:** they keep reading everything and writing only their own rules.
  - **Audit:** category and rule changes are audited.
- **Web:**
  - **Administration → Proctoring:** the levels; a table of every event's weight in seconds, or its fixed severity, which saves only what differs from the defaults; the accommodations offered; the app rules.
  - **Platform → App catalogue:** categories with what a hit weighs, new categories, and the inherited rules.

## Consequences

- PRD §64's configurable severities and §61's blocked/allowed apps and categories are managed in the product. The organisation's weights apply without touching each template.
- **Not built:** an organisation's own nudge texts and per-event nudge mapping. The overrides carry the nudge settings (enabled, minimum severity, cooldown, maximum); the editor exposes the weights and accommodations, and escalation, gaze and nudges are saved through the same API.
- **Later parts:**
  - D5-3: AI configuration, usage, cost and quotas.
  - D5-4: branding, the audit viewer, platform health and security settings, and localisation packs.
