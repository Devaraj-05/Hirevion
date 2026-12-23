# Measuring the screening on your own resumes

The labelled scenarios behind [the screening evaluation](2026-12-screening-v2.md) are written by
us. They show that the screening does what it is meant to do, not how often it agrees with your
recruiters about your applicants. For that it needs real resumes and people's own judgement. This
page says how to make such a set.

**Whose resumes:** only people who agreed to this use in writing. Applying for a job isn't that
agreement. Write down who agreed, until when you may keep their resume, and that an AI vendor
reads it (with `--ai live` the text goes to the vendor in your settings). They can change their
mind; then delete their file and their lines. Keep the set outside the repository: the tool
refuses a folder that git would take.

## Make the set

1. **Start a folder:** `uv run hv label-resumes --dir D:\resume-set` writes `set.yaml`.
2. **Fill in `set.yaml`:** how the people agreed, and each job's title, years, skills and duties.
   Mark a skill `mandatory` only when the job really can't be done without it: that is what the
   must-have figures are about.
3. **Put the resumes** into `resumes/<job>/`: PDF, DOCX, DOC, RTF, ODT, TXT or a picture. Take
   them as they came, scans and badly formatted ones too, and not only the good people. At least 30
   for a first look and 100 or more for a conclusion, about a third of them people you would invite.
4. **Make the sheets:** run the first command again. It writes an empty sheet for each of two
   people (`--people` for more) and `label.html`.

## Label it

- **Two people, each alone.** Each opens `label.html`, picks a number of their own, reads each
  resume and answers. Nothing leaves the computer. **Save my labels** gives a CSV: move it into the
  folder over the empty sheet.
- **Before anyone sees a score.** Someone who has seen what the tool says tends to agree with it.
- **Leave out what you can't tell.** An empty answer isn't counted.
- **What was read** (name, address, phone, companies) is optional: 20 resumes are enough to see how
  well the reading works.

## Measure

```bash
uv run hv eval-screening --labels D:\resume-set --ai live   # reading and screening
uv run hv eval-resumes --labels D:\resume-set               # the reading only
```

The report is written into the set's folder. It holds counts and shares, no names and no file
names, so you may copy it here if you want to keep it. Without `--ai live` simple stand-ins take
the AI's place: a free trial of the set, which the report calls a trial.

## Read the report

1. **Qualified, and the tool says not** comes first. It is the mistake nobody notices, because the
   person is never seen. Look at every one of them.
2. **The ranges matter more than the numbers.** "4 of 5" can be anything between 38% and 96%.
3. **Compare with "Between the people".** When two recruiters agree on 7 of 10, the tool can't be
   asked for 9.
4. **Kappa** is the agreement beyond chance: below 0.4 is weak, above 0.6 good. The second figure
   counts "strong" against "good" as a small difference.
5. **By file:** a much lower share for pictures or DOCX points to the reading, not to the judging.
