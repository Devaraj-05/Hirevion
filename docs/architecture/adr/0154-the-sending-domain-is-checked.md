# ADR-0154: The sending domain is checked

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 114
- **For whoever sets it up:** [docs/runbooks/sending-domain.md](../../runbooks/sending-domain.md).

## Context

- Gmail and Yahoo refuse or hide email whose domain doesn't prove itself with SPF, DKIM and DMARC. The runbook said "you need these records"; nobody could see whether they were right.

## Decision

- **We read what receivers read:** public DNS, through the computer's own resolvers, five seconds at most for each question. No service is asked, no email is sent.
- **SPF is read to the end,** with every `include`, because more than ten look-ups make it fail (RFC 7208, 4.6.4) and nobody sees that in the record itself. The provider in use has to be in it.
- **DKIM** is read at the selectors the provider always uses, or at `HV_MAIL_DKIM_SELECTORS`; an RSA key under 1024 bits is a problem, under 2048 a warning.
- **DMARC** needs a valid policy; `p=none` and missing reports are warnings.
- **The match is checked too.** DMARC counts SPF or DKIM only for the domain in From. Amazon SES and SendGrid write their own Return-Path, so SPF doesn't count there until a return domain of one's own is set up; `HV_MAIL_RETURN_PATH_DOMAIN` names it.
- **"Protected" means what Gmail asks of who sends in bulk:** SPF and DKIM without a problem, a DMARC record, and a match. When DNS is silent or a selector isn't known the answer is "not known", never "fine".
- **Every finding is a sentence, with the exact record to add** for Amazon SES, SendGrid, Google Workspace, Microsoft 365 or a server of one's own. "…" stands for what only the provider knows.
- **Reverse DNS** is checked only for a server of one's own; providers look after theirs.
- **Three places show it:** `hv domain-check`, Settings → Email domain for administrators, and a line in the dialog before an email to more than one candidate while the domain isn't protected. It warns; it doesn't stop anyone.
- **One report for the installation, kept for an hour,** since one domain sends for every organisation.

## Consequences

- The sentences are written once, in English, in `mail/domain_check.py`, for the terminal and the page. Each has a code, so another language can be added to the page later.
- The organisation's domain is told from its ending by a short rule (co.in, com.au), not by the Public Suffix List. A rare ending could be judged wrongly for the match; the records themselves aren't affected.
- Whether emails are really signed can only be seen in an email that arrived. The guide says how to look.
