# ADR-0141: Candidates' code is run against tests, in throwaway containers behind a queue

- **Status:** Accepted; supersedes the "never executed" part of 0033, amends 0104, 0107 and 0108
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit item Q79)

## Context

- PRD §46 asks for a secure sandbox and §47 for test results. ADR-0033 dropped both by a product-owner decision of October 2026; the owner reversed it for the audit of December 2026.
- An AI that reads code can be wrong where a test isn't. Code from strangers is also the most dangerous input the platform has.

## Decision

- **A runner of its own.** `python -m hirevion_core.coding.sandbox` (locally `hv code-runner`) takes jobs from two Valkey lists and answers on a third. It has no database, storage or AI access and listens on no port. The API and the workers have no Docker access.
- **One container per answer, removed afterwards.** No network, no mounts, read-only root, a 96 MB scratch folder in memory (without execute permission for interpreted languages), user 65534, no capabilities, no new privileges, Docker's seccomp profile, 1 CPU, 256 to 640 MB of memory without swap, 96 processes, limits on open files and file size, no logs. The images are built here from pinned bases and never pulled by the runner. `HV_RUNNER_RUNTIME=runsc` puts gVisor under it.
- **The right answers never go in.** A job holds the code and the inputs. The results come back as data and are compared outside, so code can't read the answers or declare itself right. Time is measured outside too. What a container prints is untrusted, cut to size, and only lines with the job's own random mark count.
- **A test that hangs or kills its container costs that test.** The rest go on in a new container, at most three times.
- **When the runner is away nothing waits.** It says every few seconds that it is there; without that a job is "not run" at once. The interview and the evaluation go on, the result says why, and it never counts against the candidate.
- **Languages:** Python, JavaScript, TypeScript, SQL (on SQLite), Java, C++, C# and Go, in six images of about 1 GB together.
- **In the interview** the candidate may run the question's examples (6 times a minute, 40 per question) unless the recruiter turned that off when scheduling. The other tests are run once, after the interview. The box stays a plain text box: no completion, no debugger.
- **`coding_runs`** keeps every run and can't be changed by the product.

## Tested

`test_code_sandbox.py` runs hostile programs against the real Docker: endless loops, a fork bomb, a memory bomb, endless output, reading the host's environment and files, the network, writing outside the scratch folder, links out of it, killing the harness, looking for the answers and faking a pass. `test_code_languages.py` runs the same task in every language with an image.

## Consequences

- A container shares the machine's kernel. **In production the runner belongs on a machine of its own, with gVisor or a virtual machine under it.** gVisor was not tested here; the development PC doesn't have it.
- The runner reaches Valkey, which also holds sessions. Give it a Valkey user limited to `hv:code:*` in production.
- Each environment has to build the images (`hv code-images`) and start the runner, and has to rebuild them for security updates.
- SQL is run on SQLite. A query that only works in another database fails its tests; the question's text says which tables it has, not which database.
