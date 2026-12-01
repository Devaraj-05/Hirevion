# ADR-0060: Organisation branding

- **Status:** Accepted
- **Date:** 2026-12-01
- **Sub-project:** D5-4b (SP-22: administration and governance)
- **Request:** the product owner, 2026-11-26: "implement D5".

## Context

- **What master plan §6.18 asks for:** branding for the web app, emails, the candidate portal, the desktop app and the third-eye page.
- **What PRD §9 asks:** the organisation admin manages branding.
- **What exists:** every surface showed Hirevion's own name and colours. Emails had a fixed indigo button and a "Hirevion" footer.

## Decision

- **What an organisation sets** (Administration → Branding, `admin.branding.manage`). These live in `organization_settings.branding`, and changes are audited (`branding.changed`, `branding.logo_changed`):
  - **The name candidates see:** its own name when left empty; 80 characters at most. Candidate emails use it in their text too (the invitation's company, request acknowledgements), not only in the footer.
  - **Partial changes:** a field left out of a change is kept; null (or an empty name) clears it.
  - **An accent colour:** the colour of buttons in emails and on candidate pages. White text on it must reach WCAG AA (4.5:1). A lighter colour is refused, not adjusted, and the page shows the ratio as you type.
  - **A logo:** PNG, JPEG or WebP, 256 KiB at most.
    - The type is recognised from the bytes, never from the file name or the type the browser sent.
    - SVG is refused, because it can carry script.
    - Logos are kept in `brand_logos` by their SHA-256. Uploading a new logo removes the old one.
- **The public logo URL** (`/api/v1/branding/logos/{sha256}`):
  - **No sign-in**, so email clients and candidates' browsers can load it.
  - **What it serves:** only a logo that is an active organisation's current one, read through the definer function `brand_logo(sha)`. A replaced logo, or a suspended organisation's, is a 404.
  - **Headers:** cached as immutable, and sent with `nosniff` and a `default-src 'none'` policy.
  - **Why this isn't a leak:** a logo isn't secret, and the hash can't be guessed.
- **Emails** (this part):
  - `queue_mail` puts the organisation's brand into the queued email. The consumer makes the logo URL absolute with `HV_WEB_ORIGIN`.
  - **The layout shows:** the logo at the top, an accent rule, buttons in the accent, and "{name} · sent with Hirevion" at the foot.
  - Mail queued before this change, for the platform's own staff, or for an organisation the session can't see, keeps Hirevion's look.
  - **The queued brand is checked again** when the email is rendered (a colour, a name, and a logo path under the logo URL), so a malformed payload can't put anything else into the email's styles or links.
- **The recruiter app** (this part): the session (`/auth/session`) carries the display name, the accent and the logo path. With a logo, the sidebar shows it and the chosen name instead of Hirevion's mark. The app's own colours stay Hirevion's: its tokens are tuned for contrast in light and dark themes.
- **Candidate surfaces** (D5-4b-2). Each takes the brand (`name`, `accent_color`, `logo_url`) from a response it already loads:
  - **The candidate portal:** from its session. Once signed in, the header shows the logo and the name over an accent rule.
  - **The desktop app:** from sign-in and the profile.
    - **How the logo arrives:** the app's Rust side fetches it itself. It accepts only a logo path with a SHA-256, and only PNG, JPEG or WebP of at most 256 KiB (enforced while reading). It waits 3 seconds at most, so sign-in is never held up for long, and keeps the last logo by its path for the rest of the run. It hands the webview a `data:` URL, so the webview's image policy stays `'self' data: blob:` and it loads no remote image.
    - **What shows:** the logo and the name in the top bar, and the name on the interview cards.
    - **What doesn't change:** the interview screen keeps its owner-designed palette (C8-12).
  - **The phone page:** from the pairing it redeems. It shows the logo and an accent rule over the title, and the brand's name as the company.
  - **Defensive checks:** each surface takes the logo only as the API's logo path, or the app's own `data:` image, and the accent only as `#rrggbb`.
- **The gateway** (local Caddy): the candidate portal's origin, the phone page's origin and its tunnel now also pass `/api/v1/branding/logos/*` to the API. Every other API route stays closed to them. The phone origin's API routes now send the upstream's host name, as the tunnel's do, since the API answers only its own host names.

## Consequences

- An organisation's candidates see its name and logo from the first email onwards. Its buttons stay readable whatever colour it picks.
- A logo change reaches mail queued afterwards. Mail already in the queue keeps the brand it was queued with.
- The public logo route is the one unauthenticated read of organisation data. It is limited to that image, by its hash.
