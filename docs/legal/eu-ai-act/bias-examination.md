# Looking for bias

Whether groups of people fare differently, and whether there is a good reason. **State: never done on real people.** This page is the plan and the instructions, so that a pilot can do it.

## What is known without asking anybody

- The AI reads resumes without name, contact details, photo, age or remarks about the person ([`test_the_ai_reads_blind_passages`](../../../backend/core/tests/db/test_screening_engine.py)). That removes the plainest cause of bias. It doesn't remove others: a college, a gap, a hobby or a way of writing can stand for a group.
- The analytics page compares how often people from each location and each source are shortlisted, and flags a rate under four fifths of the highest ([`test_adverse_impact_flags_a_group_under_four_fifths`](../../../backend/api/tests/test_analytics_api.py)). Neither says much about sex, age, religion, caste or disability.
- Hirevion holds none of those facts, unless an organisation asks for them. Then candidates may give some, freely, and they are kept apart from everything about hiring: [the first way](#way-1-the-group-figures-in-the-product) below.

## May we ask?

**In the EU,** Article 4a of the AI Act allows a provider to process special categories of data (origin, religion, health and so on) to find and correct bias, when nothing else works. All of these must hold: made-up or anonymous data isn't enough; the data is pseudonymised and protected; few people have access, and it is recorded who; nobody else gets it; **it is deleted once it has served**; and the record of processing says why it was needed. Deployers may do the same under the same conditions. It is allowed, and nobody is obliged by that article. The GDPR applies beside it.

**In India,** consent under the DPDP Act, for this purpose alone.

**Everywhere:** voluntary, with "I'd rather not say" as an answer, asked by somebody who doesn't decide about the candidate, and with no effect on the application. Ask a lawyer to read the form first.

## Two ways

| | The group figures in the product | A file and `hv bias-check` |
|---|---|---|
| Good for | Watching all the time | An examination at one moment: a pilot, a new model, a suspicion |
| Groups | Sex, age band, disability; in India also caste category; in the US race or ethnicity and veterans | Any that you ask about |
| Compared | The whole organisation, by calendar year | What you choose, and people for the same job with each other |
| Facts at once | Sex and race together, in the US file | Any two or more |
| Smallest group | 10, unless set otherwise (5 to 100) | 5; nothing concluded under 30 |
| Where the answers are | Sealed in the product, until their day | In your file, until you delete it |

Start with the first where the law allows it. Use the second when a figure looks wrong, because only there can you look inside one job, or when the first has too few answers.

## Way 1: the group figures in the product

Off, until an organisation admin confirms that legal advice was taken for the country (*Settings*, *Fairness details*). Then candidates find a page in their portal, apart from applying, where every question may stay empty.

- **Nobody can read a person's answers, except that person:** no recruiter, no admin, and none of the product's services ([`test_no_role_of_the_product_can_read_the_table`](../../../backend/core/tests/db/test_protected_details.py), [`test_protected_details_are_for_the_person_alone`](../../../backend/api/tests/test_past_and_protected_api.py)). They never reach the AI. The candidate can change or delete them.
- **Organisation admins see figures about groups:** the selection rate at each step (shortlist, interview, selected), the share scored above the middle, the impact ratio, Fisher's exact test, and gaps in scores with their range ([`test_rates_and_impact_ratios_follow_the_four_fifths_rule`](../../../backend/core/tests/test_protected_figures.py), [`test_score_gaps_come_with_a_range`](../../../backend/core/tests/test_protected_figures.py)).
- **Small groups are hidden,** and so is whatever would give them away ([`test_no_small_number_can_be_worked_out_from_what_is_shown`](../../../backend/core/tests/test_protected_figures.py)). In the first months that will be most of them.
- **In the EU,** set the days the answers are kept to as few as the examination needs. The 730 that are set at first are hard to defend under Article 4a.

Read the figures every three months with [the table below](#reading-the-result), and go on with [After a finding](#after-a-finding). How it is built: [ADR-0143](../../architecture/adr/0143-protected-details-kept-apart.md).

## Way 2: a file

**1. Decide beforehand** which groups, which stage (shortlisted, selected), which period and what would count as a finding. Write it down before anybody sees a figure. Below: the limits the tool uses.

**2. Ask.** After the decision is best: nobody can then think the answer mattered. Suggested questions, each with "I'd rather not say": sex or gender; age in bands (under 25, 25 to 34, 35 to 44, 45 to 54, 55 and over); disability; and, where the law allows and it matters locally, ethnic origin, caste category, religion, first language.

**3. Make one file,** a CSV with a line for each person. No name, no email, no number of any kind.

```csv
sex,age_band,first_language,job,selected,score
woman,25 to 34,Hindi,backend,yes,72
man,35 to 44,,backend,no,64
```

- `selected`: yes or no, for the stage you chose. `score`: the resume's or the interview's. At least one of them.
- `job`: any word that tells jobs apart. With it, people are compared only with others for the same job.
- Every other column is a way of grouping. Leave a cell empty for "I'd rather not say".

One trusted person puts the answers and the results together, then removes whatever connected them. The tool stops when a column looks like it could identify somebody.

**4. Run it** on that person's own computer:

```sh
uv run hv bias-check groups.csv --together sex,age_band --report bias-2027-06.md
```

It reads the file and nothing else, uses no network and no database, and stores nothing.

**5. Delete the file.** Keep the report: it has groups and no people.

## Reading the result

The same figures in both ways. The limits on small groups are those of the file; the product's are stricter.

| Figure | What it is | Look closer when |
|---|---|---|
| Selection rate | Share of the group that was selected, with its 95% range | - |
| **Impact ratio** | The group's rate over the highest group's | Under 0.80 (the "four-fifths rule" of the US agencies; the EU has no number of its own) |
| Chance | How often luck alone gives a difference this large (Fisher's exact test) | Under 0.05, together with a low ratio |
| **Score gap** | Points above or below everybody else for the same jobs, with its 95% range | Lower by a fifth of the usual spread or more, and the range doesn't reach zero |

- Groups under 5 people aren't shown: a figure would be about somebody you could name. Under 30, the figures are shown and nothing is concluded.
- `--together` looks at two facts at once, because women over 45 can be worse off while women and people over 45 each look fine.
- **A clean result isn't proof of fairness.** With few people, large differences stay invisible. Who answered and who didn't can also bend it.
- **A finding isn't proof of discrimination.** It is a duty to look.

**Proof that the figures are right:** [`test_the_ratio_is_of_the_highest_groups_rate`](../../../tools/devcli/tests/test_group_check.py), [`test_the_exact_test_gives_the_published_values`](../../../tools/devcli/tests/test_group_check.py), [`test_a_score_gap_is_measured_inside_each_job`](../../../tools/devcli/tests/test_group_check.py), [`test_fewer_than_five_people_are_never_shown`](../../../tools/devcli/tests/test_group_check.py), [`test_a_column_that_says_who_somebody_is_stops_the_run`](../../../tools/devcli/tests/test_group_check.py).

## After a finding

1. **Where does it begin?** Compare at each stage: who applied, who was shortlisted, who was selected.
2. **Which criterion?** Each must-have shows how many people it turns away. Take the strictest out and rank again.
3. **Is that criterion needed for the job?** If not, remove it. If yes, write down why.
4. **Was it the AI or the people?** Have two people read 20 resumes of the group and 20 others, without scores.
5. **Correct it,** measure again, and add a line to the [register](risk-register.md). When the cause is in the product, tell Hirevion: it may be a [serious incident](monitoring-and-incidents.md#serious-incidents).

## Speech, separately

An accent the speech recognition knows less well costs its speaker points before anybody judged anything. `hv eval-stt` measures wrong words by group from recordings of people who agreed ([guide](../../evals/stt-guide.md)). Aim: no group with more than one and a half times the wrong words of the best. That number is ours and not a standard.

## When

| When | Who | Which |
|---|---|---|
| Before the first customer | Hirevion | Speech by accent, with 20 or more speakers; `hv eval-screening` on labelled resumes |
| At the end of a pilot, from about 200 people | The customer, with Hirevion | The whole plan above |
| Every three months, where the voluntary details are switched on | The customer | The group figures in the product |
| Every year, and after a new model or scoring rule | The customer | The same as after the pilot, compared with the year before |

## Record

| Date | Period and jobs | People | Groups | Result | What was done | Report |
|---|---|---|---|---|---|---|
| - | None yet | - | - | - | - | - |
