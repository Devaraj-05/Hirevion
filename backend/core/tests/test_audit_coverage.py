"""PRD §97 audit coverage (SP-23, ADR-0066): every action the PRD asks to be audited is written by
the code and checked against `audit_logs` by at least one test.

The map below names, for each §97 line, the audit actions that record it. It is checked against
the PRD's own list, so a line added there fails here until it is mapped, written and tested.
"""

import ast
import pathlib
import warnings
from collections.abc import Iterator

ROOT = pathlib.Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
PRD = ROOT / "AI_Recruitment_Platform_Complete_PRD.md"

AUDITED: dict[str, tuple[str, ...]] = {
    "Login/logout": ("auth.login.succeeded", "auth.logout"),
    "Job created/changed": ("job.created", "job.imported", "job.updated"),
    "JD uploaded/changed": ("job.jd_uploaded", "job.jd_applied"),
    "Resume uploaded": ("resume.uploaded",),
    "Screening executed": ("screening.requested",),
    "Candidate shortlisted/rejected": (
        "application.shortlisted",
        "application.rejected",
        "hiring.status_changed",
        "hiring.decided",
    ),
    # The interview's own events append to the audit chain as `interview.<action>`
    # (`lifecycle.record_event`), so these two are written through `transition`/`record_event`.
    "Interview created": ("interview.created",),
    "Interview configuration changed": ("template.updated", "interview_defaults.changed"),
    "Invitation sent": ("interview.invited",),
    "Report viewed": ("report.viewed",),
    "Recording viewed": ("recording.viewed",),
    "Report downloaded": ("report.downloaded",),
    "Score modified": ("score.modified",),
    "Proctor event dismissed": ("proctoring.event_reviewed",),
    "Permissions changed": ("role.updated", "user.roles.changed"),
    "AI configuration changed": ("ai.configuration_changed",),
}
# Where each audit writer takes the action: `audit.record(session, actor, action, ...)`,
# `IdentityService._record(session, org, user, action, ...)`, and the interview's
# `lifecycle.record_event(session, interview, action, by)` and
# `lifecycle.transition(session, interview, target, action, by)`. `AuditEntry(action=...)` too.
AUDIT_WRITERS = {"record": 2, "_record": 3}
# Actions passed to a writer through a table, not as a literal: each is checked to be in its module.
THROUGH_A_TABLE = {
    "application.shortlisted": "core/src/hirevion_core/screening/workflow.py",
    "application.rejected": "core/src/hirevion_core/screening/workflow.py",
}
EVENT_WRITERS = {"record_event": 2, "transition": 3}


def prd_items() -> list[str]:
    section = PRD.read_text(encoding="utf-8").split("# 97. Audit Logging", 1)[1]
    block = section.split("```text", 1)[1].split("```", 1)[0]
    return [line.strip() for line in block.splitlines() if line.strip()]


def python_files(kind: str) -> Iterator[pathlib.Path]:
    for package in sorted(BACKEND.iterdir()):
        yield from sorted((package / kind).rglob("*.py")) if (package / kind).is_dir() else ()


def constants(tree: ast.AST) -> set[str]:
    return {
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }


def written_actions(tree: ast.AST, writers: dict[str, int], entries: bool) -> set[str]:
    """The string constants passed as the action to `writers` (by position or `action=`), and to
    `AuditEntry(action=...)` when `entries`. A conditional action gives both of its strings."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        arguments: list[ast.expr] = [k.value for k in node.keywords if k.arg == "action"]
        if name in writers and len(node.args) > writers[name]:
            arguments.append(node.args[writers[name]])
        if name in writers or (entries and name == "AuditEntry"):
            for argument in arguments:
                found |= constants(argument)
    return found


def parsed(kind: str) -> dict[pathlib.Path, ast.AST]:
    with warnings.catch_warnings():  # other files' escape sequences are their own linters' business
        warnings.simplefilter("ignore", SyntaxWarning)
        return {path: ast.parse(path.read_text(encoding="utf-8")) for path in python_files(kind)}


def test_the_map_follows_the_prd_list() -> None:
    assert list(AUDITED) == prd_items()


def test_every_audited_action_is_written_by_the_code() -> None:
    sources = parsed("src")
    written = set().union(*(written_actions(t, AUDIT_WRITERS, True) for t in sources.values()))
    written |= {
        action
        for action, module in THROUGH_A_TABLE.items()
        if action in constants(sources[BACKEND / module])
    }
    events = {
        f"interview.{action}"
        for tree in sources.values()
        for action in written_actions(tree, EVENT_WRITERS, False)
    }
    lifecycle = sources[BACKEND / "core/src/hirevion_core/interviews/lifecycle.py"]
    assert any(
        isinstance(n, ast.JoinedStr) and ast.unparse(n) == "f'interview.{action}'"
        for n in ast.walk(lifecycle)
    ), "lifecycle.record_event no longer writes interview.<action> to the audit chain"
    missing = {
        item: action
        for item, actions in AUDITED.items()
        for action in actions
        if action not in (events if action.startswith("interview.") else written)
    }
    assert missing == {}


def code_of(function: ast.FunctionDef | ast.AsyncFunctionDef, text: str) -> str:
    """The function's statements, without its docstring."""
    body = function.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    return "\n".join(ast.get_source_segment(text, stmt) or "" for stmt in body)


def reads_the_audit_log(code: str) -> bool:
    """Through `audit_logs`, `AuditLog`, the `audit_count` fixture, a local helper (`audited`,
    `audit_actions`) or the audit-log API."""
    return "audit" in code.lower()


def test_every_audited_action_is_checked_against_the_audit_log_by_a_test() -> None:
    """A test function that reads the audit log and names the action, as a string of its own or
    quoted inside its SQL. (A module-wide mention isn't enough: the name has to be in the test
    that reads the log.)"""
    here = pathlib.Path(__file__).resolve()
    actions = [a for group in AUDITED.values() for a in group]
    checked: set[str] = set()
    for path, tree in parsed("tests").items():
        if path.resolve() == here:
            continue
        text = path.read_text(encoding="utf-8")
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                and node.name.startswith("test_")
            ):
                continue
            code = code_of(node, text)
            if not reads_the_audit_log(code):
                continue
            named = constants(node)
            checked |= {a for a in actions if a in named or f"'{a}'" in code}
    assert [a for a in actions if a not in checked] == []
