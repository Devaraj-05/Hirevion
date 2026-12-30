# ADR-0151: A careers page for each organisation, with a form to apply

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 104
- **Request:** the product owner, 2026-12-22: "first complete all the 68 partially implemented".
- **Adds to:** [ADR-0012](0012-web-app-architecture.md) (the hosts), [ADR-0060](0060-organisation-branding.md) (name, logo, colour), [ADR-0121](0121-emails-to-candidates-and-what-became-of-them.md) (the gateway rule) and ADR-0144 (the consent for later jobs).

## Context

- An organisation could only upload resumes or read its jobs over the API. Someone looking for work had nowhere to see the jobs or to apply.
- A public form that takes files and sends emails invites programs, and can tell a stranger who has applied where.

## Decision

- **On the candidates' host,** at `/careers/<address>`, with a tree of its own (`app/careers`): the organisation's name, logo and colour, and none of the portal's navigation. The recruiter host doesn't have these pages. An admin chooses the address, writes the text above the jobs and switches the page on in Settings, Careers page. It is off until then.
- **A job is shown when its recruiter says so** (the job's Description tab), while it is open and until its last day. The recruiter can add up to 12 questions (text, one of several, number, yes or no). A question about a protected part of someone's life is refused. An answer changes no score and turns nobody away.
- **An organisation is found by its address** through one `SECURITY DEFINER` function owned by `hirevion_scheduler`, which gives back only its id, and only while the page is on. Everything after that is read inside the organisation.
- **Applying is two steps.** The form is checked and kept as "waiting", and an email asks the person to confirm. Only the button on that page makes it an application; opening the link does nothing, as mail programs open links. What isn't confirmed within 48 hours is deleted with its file.
- **Then it is an ordinary application** with the source `careers`: the document goes through the pipeline, the masking and the screening like an uploaded one. The confirmed address decides whose record it is. What the resume prints (another address, a phone number, a name) can only mark a possible duplicate for a person to look at, or anyone could write into someone else's record.
- **A second application to the same job** is added to the first one, and the team sees "Applied again" with the new answers.
- **Nobody learns who has applied.** The form's answer is the same for a known and an unknown address, and when a mailbox has had its five emails for the day. Only the mailbox's owner is told more.
- **Programs are kept out without another company's tracker:** a field people don't see, a signed ticket for one form that is good from 3 seconds to 24 hours and once, a sum the browser works out unseen (SHA-256, 16 bits), and limits: 30 forms an hour from one address, 200 from its network, five emails a day to one mailbox. A browser without scripts can't do the sum, so 6 an hour are taken from its address.
- **It works without scripts.** The pages are made on the server, the filters are a plain form, and the browser can post the application itself; the API then answers with a page.
- **Three agreements, asked one by one:** to use what was sent for this job, to let software read the resume while people decide, and, only if they want, to be kept for later jobs, for as long as the organisation's own retention setting says (ADR-0144's record; the portal takes it back). The exact words, the language and the versions of the policies are stored with the application.
- **Only our own page may send the form:** the CSRF check wants the candidates' origin for `/api/v1/careers/*`, and no session is read there.
- **Search engines** get structured data (schema.org JobPosting), one canonical address, a sitemap for each organisation and a `robots.txt` that opens the careers pages and nothing else. A closed job has no form and no structured data and asks not to be listed. The pay is left out of the structured data, as a job doesn't say whether it is for a month or a year.
- **On the customer's own website** it is a plain link to copy. The pages can't be put in a frame, like every page of the product.

## What a deployment has to do

- Let `/api/v1/careers/*` through on the candidates' host, beside `/api/v1/portal/*`, with bodies of up to 11 MB. The local Caddyfile does.
- Set `HV_API_TRUSTED_PROXIES` to the gateway and to the web server: the pages are made there, and it passes the visitor's address on. Without it every visitor counts as one address, and the limits are reached by everyone together. The gateway must replace an `X-Forwarded-For` that a visitor sends.
- Set `HV_MAIL_KEY`: the tickets and the links in the emails depend on it.

## Consequences

- The portal has a page "Your applications": received, in review, interview or answered. It never shows a score.
- A careers page is on the internet for anyone. The limits are per address, so a large attack from many addresses still has to be stopped by the deployment's own firewall.
- The ticket and the limits need Valkey. Without it the form refuses, rather than taking everything.
- **Left out:** an organisation's own domain (it needs certificates and DNS for each customer), another company's captcha, and a feed for job boards.
- **Rejected:** counting an application at once and confirming later (anyone could apply in someone's name); an iframe or a script for the customer's website (it would need the pages to be framed, and a script there would run in the customer's page).
