# 1,000 resumes for one job

`uv run hv load-resumes`, 2026-12-23. **FAILED:** 10 of 13 checks.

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
| Nothing is paid for twice | **NO** | 1026 readings of 950 different resumes (up to 8 more for the killed worker) |
| Another organisation doesn't wait for the thousand | yes | its one resume, reading: 44 s; its one resume, ranking: 22 s (limit 120 s) |
| Memory stays bounded | yes | worker 439 MB at most, api 289 MB at most |
| Pages answer quickly, at rest | **NO** | the slowest: Ranking: 100 people, 95% within 768 ms (limit 200) |
| Pages answer quickly, reading | yes | the slowest: Job, 95% within 348 ms (limit 500) |
| Pages answer quickly, ranking | **NO** | the slowest: Ranking: a page, 95% within 732 ms (limit 500) |

## Time

| Stage | By the clock |
|---|---|
| Uploading | 56 s |
| Reading, from the first upload | 13.9 min |
| Ranking | 9.6 min |
| From the first upload to the last place | 23.5 min, 43 resumes a minute |

## Calls to the AI and what they cost

| Call | Answered | Refused or failed | A usual call | Tokens in | Tokens out |
|---|---|---|---|---|---|
| `job.embed` | 1 | 0 | 0.5 s | 34 | 0 |
| `job.passages` | 16 | 0 | 0.5 s | 464 | 0 |
| `resume.embed` | 951 | 75 | 0.4 s | 50,780 | 0 |
| `resume.ocr` | 172 | 13 | 4.2 s | 172,000 | 34,210 |
| `resume.parse` | 1,026 | 79 | 6.2 s | 2,853,075 | 701,042 |
| `resume.passages` | 949 | 19 | 0.4 s | 76,318 | 0 |
| `screening.evidence` | 918 | 0 | 7.9 s | 828,010 | 199,171 |

For each resume: 4.0 calls, 3,981 tokens in and 934 out.

| At today's list prices | All | Each |
|---|---|---|
| GPT-5 mini with text-embedding-3-small | $2.83 | $0.0028 |
| Gemini 3.8 Flash with Gemini Embedding 2 | $6.26 | $0.0063 |

Tokens are estimated at four characters each. A model that thinks before it answers also bills its thinking, which isn't in these figures.

## Pages, while it worked and afterwards

| Page | Half within | 95% within | Asked |
|---|---|---|---|
| Job, reading | 108 ms | 348 ms | 287 |
| Resumes: figures, reading | 70 ms | 239 ms | 287 |
| Resumes: a page, reading | 79 ms | 296 ms | 287 |
| Ranking: figures, reading | 76 ms | 280 ms | 287 |
| Ranking: a page, reading | 83 ms | 291 ms | 287 |
| Job, ranking | 99 ms | 674 ms | 186 |
| Resumes: figures, ranking | 65 ms | 342 ms | 186 |
| Resumes: a page, ranking | 139 ms | 661 ms | 186 |
| Ranking: figures, ranking | 80 ms | 403 ms | 186 |
| Ranking: a page, ranking | 134 ms | 732 ms | 186 |
| Job, at rest | 86 ms | 233 ms | 20 |
| Resumes: figures, at rest | 45 ms | 106 ms | 20 |
| Resumes: a page, at rest | 88 ms | 167 ms | 20 |
| Ranking: figures, at rest | 57 ms | 155 ms | 20 |
| Ranking: a page, at rest | 93 ms | 215 ms | 20 |
| Ranking: 100 people, at rest | 235 ms | 768 ms | 20 |
| Ranking: by name, at rest | 131 ms | 252 ms | 20 |
| Candidates: a page, at rest | 105 ms | 182 ms | 20 |

## How it was run

- **Machine:** Windows 11, 8 logical processors, 16 GB; the database, the queue and the file store in Docker on the same machine.
- **Processes:** one API and 2 workers, each reading and ranking up to 8 at a time.
- **Files:** 773 resume, 137 scan, 30 copy, 30 version, 20 unreadable, 5 sharp, 5 long; 920 people.
- **Not read, and why:** unreadable 12, no-text 5.
- **The vendor:** at most 240 calls a minute. It refused 646 and failed 19; a refused call is asked again.
- **Another organisation:** it sent one resume when 10% were read, and asked for its ranking when 10% were ranked.
- **Killed on the way:** a worker while reading, after 165 of 402; and one while ranking, after 368 of 920.
- **Not measured:** the virus scan (switched off here) and a real vendor's own bad days.
