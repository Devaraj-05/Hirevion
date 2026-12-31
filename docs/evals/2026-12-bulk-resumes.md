# 1,000 resumes for one job

`uv run hv load-resumes`, 2026-12-31. **Passed:** 14 of 14 checks.

The files went through the real API and the real workers. A stand-in took the AI vendor's place: it answers as a perfect reader would, in a real vendor's usual time, and refuses calls beyond a limit a minute. **So the times are those of this machine with an assumed vendor, and nothing here says how well the AI reads or judges.**

## Result

| Check | | |
|---|---|---|
| No file is lost | yes | 1000 taken; 995 resumes, 3 named as skipped in their ZIP and 2 that couldn't be opened |
| Every file reached an end | yes | 0 still open |
| Every readable resume was read | yes | 980 of 980 |
| One candidate for each person, one application each | yes | 920 people; 920 candidates and 920 applications |
| Everyone is ranked, each place once | yes | 920 ranked, from 1 to 920 |
| The pages' numbers add up | yes | 980 ready and 15 not of 995; 920 ranked |
| Nothing was given up on | yes | 0 events set aside |
| Nothing is paid for twice | yes | 950 readings of 950 different resumes (up to 8 more for the killed worker) |
| A worker was killed in each stage | yes | reading, after 166 of 402; ranking, after 369 of 920 |
| Another organisation doesn't wait for the thousand | yes | its one resume, reading: 17 s; its one resume, ranking: 27 s (limit 120 s) |
| Memory stays bounded | yes | worker 466 MB at most, api 289 MB at most |
| Pages answer quickly, at rest | yes | the slowest: Ranking: 100 people, 95% within 144 ms (limit 200) |
| Pages answer quickly, reading | yes | the slowest: Job, 95% within 148 ms (limit 500) |
| Pages answer quickly, ranking | yes | the slowest: Job, 95% within 118 ms (limit 500) |

## Time

| Stage | By the clock |
|---|---|
| Uploading | 38 s |
| Reading, from the first upload | 12.5 min |
| Ranking | 8.9 min |
| From the first upload to the last place | 21.4 min, 47 resumes a minute |

## Calls to the AI and what they cost

| Call | Answered | Refused or failed | A usual call | Tokens in | Tokens out |
|---|---|---|---|---|---|
| `job.embed` | 1 | 0 | 0.5 s | 34 | 0 |
| `job.passages` | 13 | 0 | 0.7 s | 377 | 0 |
| `resume.embed` | 950 | 191 | 0.4 s | 50,731 | 0 |
| `resume.ocr` | 147 | 6 | 4.2 s | 147,000 | 29,021 |
| `resume.parse` | 950 | 63 | 6.1 s | 2,645,745 | 649,503 |
| `resume.passages` | 947 | 11 | 0.4 s | 76,129 | 0 |
| `screening.evidence` | 918 | 0 | 8.0 s | 827,907 | 199,142 |

For each resume: 3.9 calls, 3,748 tokens in and 878 out.

| At today's list prices | All | Each |
|---|---|---|
| GPT-5 mini with text-embedding-3-small | $2.66 | $0.0027 |
| Gemini 3.8 Flash with Gemini Embedding 2 | $5.89 | $0.0059 |

Tokens are estimated at four characters each. A model that thinks before it answers also bills its thinking, which isn't in these figures.

## Pages, while it worked and afterwards

| Page | Half within | 95% within | Asked |
|---|---|---|---|
| Job, reading | 69 ms | 148 ms | 298 |
| Resumes: figures, reading | 44 ms | 97 ms | 298 |
| Resumes: a page, reading | 49 ms | 102 ms | 298 |
| Ranking: figures, reading | 50 ms | 108 ms | 298 |
| Ranking: a page, reading | 53 ms | 115 ms | 298 |
| Job, ranking | 62 ms | 118 ms | 225 |
| Resumes: figures, ranking | 39 ms | 71 ms | 225 |
| Resumes: a page, ranking | 45 ms | 90 ms | 225 |
| Ranking: figures, ranking | 47 ms | 86 ms | 225 |
| Ranking: a page, ranking | 61 ms | 116 ms | 225 |
| Job, at rest | 76 ms | 138 ms | 60 |
| Resumes: figures, at rest | 36 ms | 51 ms | 60 |
| Resumes: a page, at rest | 41 ms | 52 ms | 60 |
| Ranking: figures, at rest | 43 ms | 55 ms | 60 |
| Ranking: a page, at rest | 54 ms | 90 ms | 60 |
| Ranking: 100 people, at rest | 80 ms | 144 ms | 60 |
| Ranking: by name, at rest | 56 ms | 102 ms | 60 |
| Candidates: a page, at rest | 39 ms | 64 ms | 60 |

## How it was run

- **Machine:** Windows 11, 8 logical processors, 16 GB; the database, the queue and the file store in Docker on the same machine.
- **Processes:** one API and 2 workers, each reading and ranking up to 8 at a time.
- **Files:** 773 resume, 137 scan, 30 copy, 30 version, 20 unreadable, 5 sharp, 5 long; 920 people.
- **Not read, and why:** unreadable 12, no-text 5.
- **The vendor:** at most 240 calls a minute. It refused 892 and failed 18; a refused call is asked again.
- **Another organisation:** it sent one resume when 10% were read, and asked for its ranking when 10% were ranked.
- **Killed on the way:** a worker while reading, after 166 of 402; and one while ranking, after 369 of 920.
- **Not measured:** the virus scan (switched off here) and a real vendor's own bad days.
