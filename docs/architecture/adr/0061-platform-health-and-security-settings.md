# ADR-0061: Platform health and security settings

- **Status:** Accepted
- **Date:** 2026-12-01
- **Sub-project:** D5-4c (SP-22: administration and governance)
- **Request:** the product owner, 2026-11-26: "implement D5".

## Context

- **What master plan §6.18 asks for:** for the super admin, platform health and the global AI and security settings.
- **What exists:**
  - The API has liveness and readiness probes, for orchestration rather than for people.
  - The AI routes are shown on Platform → AI (ADR-0058).
  - The security settings live in the deployment's environment (`HV_*`).

## Decision

- **Platform → Health** (`/platform/health`, `platform.health.view`). One page, refreshed every 30 seconds, each state shown as a word as well as a colour:
  - **The database and Valkey:** whether they answer, and how fast. File storage: whether it is configured.
  - **The outbox:** unpublished events and the oldest one's age.
    - Degraded after a minute, or when any event has been retried more than five times.
    - Down after ten minutes.
  - **AI calls in the last hour:** degraded when at least 10 calls were made and a fifth or more of them failed.
  - **Event streams and dead letters:** the length of each, and the newest entry's time. A dead letter from the last 24 hours makes the page degraded; older ones are listed as history. Listing is under the same 2-second limit as every probe.
  - **Why a probe failed** (timed out, or the error's type) is shown and the error is logged, never sent.
  - **Organisations** by status.
  - **The overall state** is the worst one.
  - **Cross-tenant counts** come from the definer function `platform_health()` (migration 0030). It returns aggregates only, never a tenant's rows.
- **Platform → Security** (`/platform/security`, `platform.security.manage`). This is what the deployment enforces:
  - **Staff sessions:** idle timeout, longest session, step-up window.
  - **Sign-in:** lockout and the breached-password check.
  - **Emailed links:** how long each lasts.
  - **Candidate tokens and codes.**
  - **Request limits.**

  It is read-only, for the same reason as Platform → AI: these values are set in the environment and changed by redeploying. An edit in the app would either do nothing or let one super admin weaken every organisation's security without a deployment record.

## Consequences

- The super admin sees at a glance whether mail, documents and evaluations are flowing, and where they're stuck.
- **Alerts aren't sent from here.** The §96 dashboards and alerts belong to SP-23 (Grafana is already in the local stack). This page is for a person looking.
- **Changing a security setting** is a deployment change, and the deployment's history records it. The page reads the settings the running app enforces (kept on its state), not the environment again.
- **The details are English text from the server.** Structured codes for them belong with the language packs (D5-4d).
