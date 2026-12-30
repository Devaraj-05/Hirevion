# The EU AI Act file

For the compliance officer of Hirevion, the lawyer who advises, and a customer who asks. It records what the system is, what the law asks, what is built, what is measured, and what is missing. It is a working document and not a declaration that the law is met: the list of open points below says what stands in the way of one.

Regulation (EU) 2024/1689 is read here in the consolidated text of 27 July 2026, which includes the changes of Regulation (EU) 2026/1744. Read on 2026-12-23.

## Is Hirevion a high-risk system?

**Yes.** Annex III, point 4(a), lists "AI systems intended to be used for the recruitment or selection of natural persons, in particular to place targeted job advertisements, to analyse and filter job applications, and to evaluate candidates". Screening resumes and scoring interviews are both named.

The exception in Article 6(3), for systems that don't materially influence a decision, can't be used: Hirevion profiles people (it evaluates their work and skills automatically), and a system that profiles is always high-risk.

## From when

| Date | What applies | State |
|---|---|---|
| 2 February 2025 | The prohibited practices, among them inferring emotions at work (Article 5), and AI literacy (Article 4) | In force |
| 2 August 2026 | Telling people that they talk to an AI (Article 50(1)); penalties; the right to an explanation (Article 86, see open point 9) | In force |
| 2 December 2026 | Marking synthetic sound, pictures and text in a machine-readable way (Article 50(2)), for systems that were on the market before 2 August 2026. For others since 2 August 2026 | In force; open point 7 |
| **2 December 2027** | **The duties for high-risk systems of Annex III (Chapter III, Sections 1 to 3), which is most of this file** | Final law, not yet applicable |

**What is final.** The date for high-risk systems was 2 August 2026. Regulation (EU) 2026/1744 of 8 July 2026 (the "Digital Omnibus on AI") moved it. It was published on 24 July 2026 and has been in force since 27 July 2026, so the new date is law and not a proposal.

**What isn't final:**

- The Commission's guidelines on which systems are high-risk are a draft of 19 May 2026.
- The Commission's template for the monitoring plan is due by 2 September 2027 (Article 72(3)).
- Of the ten areas for which harmonised standards were ordered, the Commission's page names one as published, for quality management (EN 18286). The others are being written.

**A system sold before 2 December 2027** falls under the duties only once its design changes significantly (Article 111(2)). Hirevion changes often, so this file doesn't count on that.

**Does it apply to a company in India?** Yes, when the system is sold in the EU, or when what it produces is used there (Article 2(1)(a) and (c)): for example an Indian company that hires for its office in Berlin.

## Who has which duties

| | Hirevion, the **provider** | The hiring organisation, the **deployer** |
|---|---|---|
| Before the first use | Risk management (Art. 9), data governance (10), technical documentation (11, Annex IV), logs (12), instructions (13), oversight measures (14), accuracy and security (15), a quality management system (17), the internal conformity assessment (43(2), Annex VI), the EU declaration (47), CE marking (48), registration in the EU database (49) | Name trained people who oversee it (26(2)); tell workers' representatives where it is used at work (26(7)); a data protection impact assessment (26(9)); public bodies also a fundamental rights impact assessment (27) and registration (49(3)) |
| During use | Keep logs at least six months (19), watch how it performs (72), report serious incidents (73), correct or withdraw (20) | Use it as the instructions say (26(1)), watch it and stop when it seems harmful (26(5)), keep logs at least six months (26(6)), tell candidates (26(11)), explain a decision when asked (86) |

The AI and speech companies behind Hirevion are suppliers. Article 25(4) asks for a written agreement with each about the information and access Hirevion needs from them.

## The documents

| Document | For whom | The law |
|---|---|---|
| [Risk register](risk-register.md) | Compliance, engineering | Article 9 |
| [Technical documentation](technical-documentation.md), in the order of Annex IV | Authorities, auditors | Articles 10, 11, 15 |
| [Human oversight](human-oversight.md) | Hiring teams, compliance | Article 14 |
| [Instructions for use](instructions-for-use.md), with the notices to give | The hiring organisation | Articles 13, 26, 50 |
| [Logs](logs.md) | Administrators, auditors | Articles 12, 19, 26(6) |
| [Looking for bias](bias-examination.md) | Whoever runs the check | Articles 4a, 10(2)(f) and (g) |
| [Monitoring and serious incidents](monitoring-and-incidents.md) | Operations, compliance | Articles 72, 73 |

Each control named in these pages links to the test or file that proves it, and [a test](../../../tools/devcli/tests/test_eu_ai_act.py) fails when a link leads nowhere, when a risk has no proof, or when the code begins to speak of emotions.

## Open points

Nobody should sign a declaration of conformity (Article 47) before these are closed.

| | Open | Who | By |
|---|---|---|---|
| 1 | **Accuracy with a real model isn't measured.** The figures there are come from invented resumes and stand-ins for the AI ([technical documentation](technical-documentation.md#accuracy-and-its-measures)) | Owner: AI keys, about 50 to 200 labelled resumes with consent, two people who score interviews | Before the first customer |
| 2 | **No bias examination has been run.** The tool and the plan exist; the data doesn't | Owner, with a pilot customer | Before 2 December 2027, better within the pilot |
| 3 | Speech recognition hasn't been measured on real Indian or other accents ([how](../../evals/stt-guide.md)) | Owner: recordings | With 1 |
| 4 | **Proctoring events are deleted after 90 days** by default, and logs must be kept at least six months. An EU customer sets at least 183 days ([logs](logs.md)) | The customer; a lawyer says whether data protection law asks for less | Before the first EU customer |
| 5 | No quality management system (Article 17), no conformity assessment, no declaration, no CE marking, no registration | Owner, with an adviser | Before 2 December 2027 |
| 6 | No written agreements with the AI and speech companies (Article 25(4)), and no data processing contracts | Owner | Before real candidates |
| 7 | The interviewer's voice is synthetic. Whether Hirevion must mark it in a machine-readable way, or its voice suppliers do, isn't settled, and nothing in the product checks for a mark | Lawyer; the suppliers | Now: Article 50(2) applies |
| 8 | No authorised representative in the EU (Article 22), which a provider outside the EU must name in writing | Owner | Before the first EU customer |
| 9 | Article 86 (the right to an explanation) isn't in the part that was postponed, but it speaks of high-risk systems, whose rules are. The product has what an explanation needs | Lawyer: from when | - |
| 10 | The risk ratings are the engineers' estimate. Somebody responsible has to accept what is left (Article 9(5)) | Owner | Before the first customer |

## Sources

All read on 2026-12-23.

- [Regulation (EU) 2024/1689, consolidated text of 27 July 2026](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02024R1689-20260727), read through the [Publications Office](https://publications.europa.eu/resource/celex/02024R1689-20260727). The consolidated text has no legal effect of its own; the two regulations in the Official Journal do.
- [Regulation (EU) 2026/1744](https://eur-lex.europa.eu/eli/reg/2026/1744/oj/eng), OJ L, 2026/1744, 24 July 2026.
- The Commission: [the AI Act](https://digital-strategy.ec.europa.eu/en/policies/regulatory-framework-ai) (updated 27 November 2026), [the timeline](https://ai-act-service-desk.ec.europa.eu/en/ai-act/timeline/timeline-implementation-eu-ai-act), [standards](https://digital-strategy.ec.europa.eu/en/policies/ai-act-standardisation) (updated 25 November 2026), [the draft guidelines on high-risk systems](https://digital-strategy.ec.europa.eu/en/library/draft-commission-guidelines-classification-high-risk-ai-systems) (updated 23 July 2026).
- On emotions in recruitment: the Commission's guidelines on prohibited practices, as [summarised by CMS](https://cms.law/en/gbr/legal-updates/eu-commission-issues-guidelines-on-prohibited-ai-practices-part-ii). The guidelines' own text wasn't read here.

India's law is a file of its own: [consent and the DPDP Act](../consent-and-dpdp.md).
