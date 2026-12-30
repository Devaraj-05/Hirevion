"""A code runner for tests that don't need the sandbox: it runs the tests' own, harmless Python
in this process, and answers as the real one does (`test_code_sandbox.py` runs the real one)."""

from __future__ import annotations

import sqlite3
from typing import Any

from hirevion_core.coding.cases import expand
from hirevion_core.coding.sandbox.jobs import CaseResult, Job, RunResult, not_run
from hirevion_core.coding.starters import plan_of, sql_name


class LocalRunner:
    def __init__(self, *, away: bool = False) -> None:
        self.away = away
        self.jobs: list[Job] = []

    async def run(self, job: Job, *, wait: float) -> RunResult:
        self.jobs.append(job)
        if self.away:
            return not_run("runner_away")
        if job.language == "sql":
            return RunResult(status="ran", cases=[self._query(job, args) for args in job.cases])
        if job.language != "python":
            return not_run("language")
        space: dict[str, Any] = {}
        try:
            exec(compile(job.code, "solution.py", "exec"), space)  # noqa: S102 (our own code)
        except SyntaxError as error:
            return RunResult(status="compile_error", error=f"SyntaxError: {error.msg}")
        assert job.signature is not None
        function = space.get(plan_of(job.signature).function)
        if function is None:
            return RunResult(status="compile_error", error="There is no such function")
        cases = []
        for index, args in enumerate(job.cases):
            made = expand(args, job.shifts[index] if job.shifts else 0)
            try:
                cases.append(CaseResult(status="ok", value=function(*made), ms=1))
            except Exception as error:
                cases.append(CaseResult(status="error", error=repr(error)))
        return RunResult(status="ran", cases=cases)

    def _query(self, job: Job, args: list[Any]) -> CaseResult:
        db = sqlite3.connect(":memory:")
        try:
            for table in job.tables:
                name, columns = sql_name(table.name), [sql_name(f.name) for f in table.fields]
                db.execute(f"CREATE TABLE {name} ({', '.join(columns)})")
                for row in args[0].get(table.name, []):
                    marks = ", ".join("?" for _ in columns)
                    db.execute(
                        f"INSERT INTO {name} VALUES ({marks})",  # noqa: S608 (our own names)
                        [row.get(column) for column in columns],
                    )
            return CaseResult(status="ok", value=[list(row) for row in db.execute(job.code)], ms=1)
        except sqlite3.Error as error:
            return CaseResult(status="error", error=str(error))
        finally:
            db.close()
