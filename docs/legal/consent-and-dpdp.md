# Consent and the Digital Personal Data Protection Act: what the product does, and what a lawyer has to answer

Written for the owner and the lawyer who reviews the candidate policies. This isn't legal advice: it records what the law's text says, what the product does about it, and what is open. Read on 2026-12-23.

## Sources

- The Digital Personal Data Protection Act, 2023 (No. 22 of 2023): [Gazette text at MeitY](https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf), also at [India Code](https://www.indiacode.nic.in).
- The Digital Personal Data Protection Rules, 2025, G.S.R. 846(E): [text](https://dpdpa.com/DPDP_Rules_2025_English_only.pdf), [the government's announcement](https://pib.gov.in/PressReleasePage.aspx?PRID=2190655).

**When it applies:** rule 1 brings the Rules in by stages. The rules on notices, security, breach reports, retention and people's rights (3, 5 to 16, 22, 23) start eighteen months after publication, about 14 May 2027. The product is built to them now.

## What the law asks and what the product does

| The law | In the product | Where |
|---|---|---|
| A notice of the personal data and the purpose, how to use one's rights, and how to complain to the Board (Act s. 5); understandable by itself, with an itemised description (Rule 3) | The desktop's terms list eleven items under three purposes, each with what it is for, then how long recordings are kept, how to take consent back, whom to write to, and the Board | `interview_session/packs/<locale>.json`, ADR-0128 |
| Consent that is free, specific, informed, unconditional and unambiguous, by a clear affirmative action, limited to what the purpose needs (s. 6(1)) | One box for each purpose and for each optional item; none is ticked in advance; an optional item can be refused without losing the interview | ADR-0128 |
| Withdrawal as easy as giving consent (s. 6(4)); what was done before stays lawful (6(5)); processing stops within a reasonable time (6(6)) | "Your consent" in the portal: one button and one confirmation. Recordings are deleted at once, and AI evaluation stops. A person answers for the rest | `candidate_portal/consent.py` |
| The organisation must be able to prove notice and consent (s. 6(10)) | Each answer is a row that is never changed: the words, their version, each policy's version, when, from where; also in the audit log's hash chain | `consents`, migration 0049 |
| Consent for a new purpose, on its own (s. 6(1)): texts to a phone | Off for everybody until they agree in the portal, for SMS and WhatsApp separately, and prove the number with a code. The words and the time are kept; STOP or one button ends it at once | `text_consents`, ADR-0153 |
| Erasure when consent is withdrawn or the purpose is served, unless a law needs the data (s. 8(7)) | Recordings, still pictures and report files are deleted by themselves. Transcripts, scores and profiles are deleted when a person of the organisation does it | `governance/retention.py`, ADR-0056 |
| Access, correction, erasure (ss. 11 and 12) | Requests in the portal; export and deletion in the recruiter app | ADR-0022, ADR-0056 |
| Grievances (s. 13), answered within 90 days at the latest (Rule 14) | The `grievance` request; the support policy names the contact | `docs/policies/support.md` |
| Naming somebody to act for you (s. 14) | The `nomination` request | the portal |
| Published contact details (Rule 9) | In the terms and the support policy. **They are placeholders until the organisation sets its own** | `docs/policies/support.md` |

## Questions for the lawyer

1. **Is it "necessary"?** The interview can't be taken without agreeing to the camera and screen recordings, unless the organisation makes them optional. Is that consent free and limited to what the purpose needs, or should they be optional for everybody?
2. **Which ground applies?** Section 7(i) allows some processing "for the purposes of employment". Does it cover applicants, and would the organisation prefer it for part of this?
3. **Whose duties are whose?** The hiring organisation decides why and how (Data Fiduciary); Hirevion works for it (Data Processor). Does a contract say so (s. 8(2))?
4. **The AI and speech companies.** The company that carries text messages (Twilio, MSG91 or Meta) joins them if an organisation turns texts on, and the privacy policy doesn't name it yet. What candidates say goes to the companies the privacy policy names, some outside India. Are there contracts with each, and are their own retention periods acceptable? ElevenLabs keeps what it processes unless the account is on its enterprise plan with zero retention.
5. **How long may the transcript, the scores and the profile be kept?** They have no automatic end date today, and after a withdrawal a person has to delete them. The law asks for erasure in both cases (s. 8(7)). How many days are acceptable?
6. **Languages.** The notice must be available in English or any language of the Constitution's Eighth Schedule (ss. 5(3) and 6(3)). The product has English only. Which languages are needed first?
7. **Age.** A person under 18 needs a parent's verifiable consent (s. 9). Does the organisation interview anybody under 18? The product doesn't ask for an age.
8. **Are the six policy texts right?** They are marked as drafts, and the product shows that. After approval, remove the draft line from each text and add a version (`docs/policies/README.md` says how).
