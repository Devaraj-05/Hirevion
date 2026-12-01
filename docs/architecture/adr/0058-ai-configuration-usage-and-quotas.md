# ADR-0058: AI configuration, usage and quotas

- **Status:** Accepted
- **Date:** 2026-12-01
- **Sub-project:** D5-3 (SP-22: administration and governance)
- **Request:** the product owner, 2026-11-26: "implement D5".

## Context

- **What master plan §6.18 asks for:**
  - AI configuration: the profile, the model and prompt version per route, and thresholds, with every change audited;
  - usage, cost and quotas;
  - for the super admin, quotas per organisation and the global AI settings.
- **What the PRD asks:** §9 lists AI configuration among what the organisation admin manages; §79 records every AI call; §97 audits "AI configuration changed".
- **What exists:**
  - Providers, models and keys are set per deployment (ADR-0003, ADR-0034). Keys live only in the server's environment.
  - Every AI call is in `ai_invocations` (purpose, provider, model, prompt version, tokens, latency, cost, status).
  - Usage events are in `usage_events`, and the `quotas` table exists (SP-01), but nothing wrote quotas and nothing showed either.
  - The screening thresholds are already the organisation's own (Screening defaults, audited as `screening.config_changed`).

## Decision

- **Administration → AI** (`/organization/ai`, `admin.ai.manage`):
  - **What runs:** shown the way `build_ai` routes the profile, by name only (a key is never read for this view):
    - `dev`: each route's provider (screening, interview) with its fast and strong models; vision and page reading go with screening; every stored vector comes from the one embedding provider; the screening fallback;
    - `production`: OpenAI for everything, with no fallback;
    - `mock`: nothing is called;
    - the speech models.
  - **What was used:** per purpose over the last 30 days, the calls, failures, the 95th-percentile latency, tokens, cost, and the models and prompt versions actually used.
  - **The budget:** this month's spend against the monthly AI budget. The budget is the platform's quota for the organisation (`ai.cost.usd`), or the deployment's default. Administrators are warned at a share they set (1–100%, default 80%).
  - **The warning share** is kept in `organization_settings.ai`. Changes are audited as `ai.configuration_changed`, with the values before and after.
- **Models stay per deployment:** an organisation can't pick its own provider or model.
  - Vendors and keys are per deployment (ADR-0003, ADR-0034).
  - A per-organisation choice would need per-organisation keys and contracts, and a model change would invalidate the screening and interview evaluation gates.
  - The organisation's thresholds are the screening thresholds (already audited) and the budget warning.
- **Administration → Usage** (`/organization/usage`, `admin.usage.view`):
  - each meter this month and last, against the organisation's quotas, with the share used;
  - the AI spend comes from `ai_invocations` for both months, so it matches the AI page.
- **Platform → Organisations → Quotas** (`/platform/organizations/{id}/quotas`, `platform.organizations.manage`):
  - **Meters:** the monthly limits on AI spend (USD), AI input and output tokens, and storage bytes. An empty field removes a limit; unknown meters and negative limits are refused. A limit of 0 shows as all used once anything is.
  - **Which organisation:** an unknown organisation is a 404; the platform itself has no quotas (409), like its other platform actions.
  - **Where it's written:** in that organisation's tenant (`switch_tenant`, row-level security unchanged). The app role may now insert, update and delete `quotas`.
  - **Audit:** `platform.quotas_changed`, recorded in both the organisation's chain and the platform's.
- **Platform → AI** (`/platform/ai`, `platform.ai.manage`): what every organisation's calls run on, the screening fallback and the default monthly budget. It is read-only, because these are set per deployment.
- **Schema (migration 0028):**
  - adds `organization_settings.ai`;
  - grants the app writes on `quotas`;
  - adds the `legal_holds` tenant index that 0026 left out (every tenant table has one).

## Consequences

- Administrators see what their AI calls cost and run on without access to any key.
- The platform can cap an organisation's monthly AI spend, and the organisation sees that cap as its budget.
- **Quotas are shown, not enforced:**
  - calls over a limit are not refused yet;
  - enforcement (refusing or downgrading calls past `ai.cost.usd`) belongs with the AI router and is left for a later part;
  - the warning share shows on the AI page; it is not emailed (A4 notifications were dropped from scope by the owner).
- Changing a model or provider is still a deployment change (environment and an evaluation run), as ADR-0034 records.
