# Monitoring and serious incidents

Article 72 asks the provider to collect and look at how the system performs, for as long as it is used. The Commission will publish a template by 2 September 2027; until then, this is the plan.

## What is watched

| What | How | How often | Act when |
|---|---|---|---|
| Errors, delays, failed AI calls, queues | [Alerts and dashboard](../../runbooks/observability.md) | All the time | An alert fires |
| Agreement between the AI and people who score blind | Settings, Scoring checks; `hv eval-agreement` | Monthly | The product says the AI agrees less with people than they do with each other |
| Decisions against the ranking | Analytics | Monthly | Under 2% (people follow it blindly) or over 30% (it isn't useful) |
| Scores against what happened later | Analytics; `hv score-results` | Quarterly, from 30 people | Higher scores go with worse results |
| Selection by location and source | Analytics | Monthly | A ratio under 0.80 |
| Selection by personal groups | [The group figures, where they are switched on, and `hv bias-check`](bias-examination.md) | The figures every three months; the check yearly, and after a big change | A group is named |
| Dismissed proctoring events | Analytics | Monthly | More than half of a kind is dismissed |
| The labelled sets | `hv eval-interviews --live`, `hv eval-consistency --live` | Before a new model, prompt or rule; monthly, as a supplier can change a model behind its name | It fails |
| Complaints and requests | Requests in the web app; the support address | Weekly | Any about unfair treatment |

The 2%, 30% and "more than half" are starting values without a basis in data. Change them once there is some.

**From the customers:** Article 26(5) obliges them to tell Hirevion about problems. The contract should say how, and ask for the monthly figures; Hirevion can't see an organisation's candidates by itself.

**Each quarter,** somebody responsible reads the figures, updates the [risk register](risk-register.md) and signs with a date.

| Quarter | Read by | Findings | Changes |
|---|---|---|---|
| - | Not in use yet | - | - |

## Serious incidents

**What counts** (Article 3(49)): the system led, directly or not, to somebody's death or serious harm to health; to an infringement of duties that protect **fundamental rights**; or to serious harm to property or the environment. For Hirevion the second is the likely one:

- a group was rejected more often because of an error or a bias in the product;
- people were rejected without a person deciding;
- the interviewer asked about religion, caste, health, pregnancy or the like;
- recordings or resumes reached strangers (this is also a data breach, with its own and shorter deadlines).

**How fast, in the EU** (Article 73, from 2 December 2027 for this kind of system in practice; act on it now):

| Case | Report to the market surveillance authority of the country where it happened |
|---|---|
| Most serious incidents | At once when a link with the system is likely, and at the latest **15 days** after learning of it |
| A death | At once, at the latest **10 days** |
| A widespread infringement | At once, at the latest **2 days** |

An incomplete first report is allowed. **A personal data breach** goes to the data protection authority: within 72 hours in the EU (GDPR, Article 33); in India without delay to the Board and the people concerned, with details within 72 hours (DPDP Rules, Rule 7).

### What to do

1. **Stop the harm** (first hour). Stop the use for the job, the organisation or the platform: [how](human-oversight.md#how-to-stop-it).
2. **Keep everything.** Put a legal hold on the candidates and interviews. Don't change prompts, models or data: Article 73(6) forbids changing the system in a way that hides the cause before the authority knows. Note the versions.
3. **Say who leads.** One person, with the right to decide. Start a log with times.
4. **Tell** the customers concerned the same day; they must tell the authority if they can't reach Hirevion.
5. **Find out** who was affected: the [logs](logs.md) give versions, inputs and decisions. Is a link with the system likely? If so, the clock runs.
6. **Report** within the time above.
7. **Put it right for the people:** look at their cases again by hand, tell them, invite them again.
8. **Correct the product,** add the case to the labelled set or the guard's list so that it can't come back unseen, and update the register.
9. **Write it down** below.

| Date | What happened | People affected | Reported to, when | Cause | What changed |
|---|---|---|---|---|---|
| - | None | - | - | - | - |

**To fill in before the first EU customer:** the person who leads, their deputy, the authorised representative in the EU, and the addresses of the authorities in the countries served.
