"""Which provider serves which AI task (owner decision, ADR-0034): OpenRouter reads job
descriptions and resumes and screens them; NVIDIA Nemotron asks the interview questions and
evaluates the answers."""

import ast
from pathlib import Path

import pytest
from pydantic import ValidationError

from hirevion_core.ai.routing import INTERVIEW, SCREENING, route_for
from hirevion_core.ai.settings import AiSettings

REPO = Path(__file__).resolve().parents[3]


def test_the_provider_keys_load_from_the_env_file_in_any_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("NEMOTRON_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    env.write_text("nemotron_API_KEY=n-key\nOpenRouter_API_KEY=o-key\n", encoding="utf-8")
    settings = AiSettings(_env_file=env)  # type: ignore[call-arg]
    assert settings.nemotron_api_key.get_secret_value() == "n-key"
    assert settings.openrouter_api_key.get_secret_value() == "o-key"
    assert (settings.screening_provider, settings.interview_provider) == ("openrouter", "nemotron")
    # If OpenRouter isn't working, screening uses Nemotron; every vector comes from Nemotron.
    assert (settings.screening_fallback, settings.embedding_provider) == ("nemotron", "nemotron")


@pytest.mark.parametrize(
    ("purpose", "route"),
    [
        ("jd.extract", SCREENING),
        ("jd.embed", SCREENING),
        ("job.embed", SCREENING),
        ("resume.parse", SCREENING),
        ("resume.ocr", SCREENING),
        ("screening.assess", SCREENING),
        ("screening.rank", SCREENING),
        ("questions.generate", INTERVIEW),
        ("interview.analyze", INTERVIEW),
        ("interview.follow_up", INTERVIEW),
        ("evaluation.question", INTERVIEW),
        ("evaluation.synthesis", INTERVIEW),
        ("evaluation.coding", INTERVIEW),
    ],
)
def test_each_task_has_its_provider(purpose: str, route: str) -> None:
    assert route_for(purpose) == route


def test_a_task_without_a_route_is_refused_rather_than_guessed() -> None:
    with pytest.raises(ValueError, match="no AI route"):
        route_for("payroll.calculate")


def _purpose_argument(call: ast.Call) -> ast.expr | None:
    for keyword in call.keywords:
        if keyword.arg == "purpose":
            return keyword.value
    return call.args[1] if len(call.args) > 1 else None


def _called_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    return call.func.attr if isinstance(call.func, ast.Attribute) else None


def _defaults(function: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, ast.expr]:
    """Each parameter's default, positional or keyword-only."""
    positional = [*function.args.posonlyargs, *function.args.args]
    found = {
        argument.arg: default
        for argument, default in zip(
            positional[len(positional) - len(function.args.defaults) :],
            function.args.defaults,
            strict=True,
        )
    }
    found.update(
        {
            argument.arg: default
            for argument, default in zip(
                function.args.kwonlyargs, function.args.kw_defaults, strict=True
            )
            if default is not None
        }
    )
    return found


def _purposes_in(tree: ast.Module, where: str) -> tuple[set[str], list[str]]:
    """Each `AiContext(...)`'s purpose: a literal, a module constant, or, for a parameter, its
    default and the literals the enclosing function's callers in the module pass. Module constants
    named `PURPOSE` or `*_PURPOSE` count too, since other modules pass them (`ocr.JD_PURPOSE`).
    A constant mapping's purposes count when one is looked up in it. Usage a vendor reported by
    itself (`recorder.note`: the interview's voice and hearing) is no call to route. Anything
    else is unresolved."""
    mappings: dict[str, list[ast.expr]] = {
        node.target.id: node.value.values
        for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and isinstance(node.value, ast.Dict)
    }
    noted = {
        inner
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _called_name(node) == "note"
        for inner in ast.walk(node)
    }
    constants = {
        target.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    found: set[str] = {
        value for name, value in constants.items() if name == "PURPOSE" or name.endswith("_PURPOSE")
    }
    unresolved: list[str] = []
    functions = [
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]
    for function in functions:
        positional = [
            argument.arg for argument in (*function.args.posonlyargs, *function.args.args)
        ]
        keyword_only = [argument.arg for argument in function.args.kwonlyargs]
        defaults = _defaults(function)
        for call in ast.walk(function):
            if not (isinstance(call, ast.Call) and _called_name(call) == "AiContext"):
                continue
            if call in noted:
                continue
            purpose = _purpose_argument(call)
            if (
                isinstance(purpose, ast.Subscript)
                and isinstance(purpose.value, ast.Name)
                and purpose.value.id in mappings
            ):
                # The names among them are constants of their own modules, found there.
                found |= {
                    value.value
                    for value in mappings[purpose.value.id]
                    if isinstance(value, ast.Constant) and isinstance(value.value, str)
                }
                continue
            if isinstance(purpose, ast.Constant) and isinstance(purpose.value, str):
                found.add(purpose.value)
            elif isinstance(purpose, ast.Name) and purpose.id in constants:
                found.add(constants[purpose.id])
            elif isinstance(purpose, ast.Name) and purpose.id in (*positional, *keyword_only):
                default = defaults.get(purpose.id)
                resolved = (
                    default.value
                    if isinstance(default, ast.Constant) and isinstance(default.value, str)
                    else constants.get(default.id)
                    if isinstance(default, ast.Name)
                    else None
                )
                if resolved is not None:
                    found.add(resolved)
                callers = [caller for caller in calls if _called_name(caller) == function.name]
                if resolved is None and not callers:
                    unresolved.append(f"{where}:{call.lineno}")
                index = positional.index(purpose.id) if purpose.id in positional else None
                for caller in callers:
                    passed = next(
                        (k.value for k in caller.keywords if k.arg == purpose.id),
                        caller.args[index]
                        if index is not None and index < len(caller.args)
                        else None,
                    )
                    if isinstance(passed, ast.Constant) and isinstance(passed.value, str):
                        found.add(passed.value)
                    elif passed is not None or resolved is None:
                        unresolved.append(f"{where}:{caller.lineno}")
            else:
                unresolved.append(f"{where}:{call.lineno}")
    return found, unresolved


def test_every_task_in_the_code_has_a_route() -> None:
    """A new purpose must be given a provider before it ships."""
    found: set[str] = set()
    unresolved: list[str] = []
    for package in ("core", "api", "interview_agent"):
        for path in (REPO / "backend" / package / "src").rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            purposes, unknown = _purposes_in(tree, path.name)
            found |= purposes
            unresolved += unknown
    assert not unresolved, f"purposes this test can't read: {unresolved}"
    # The scan reaches each way purposes are written: constants, aliases and call sites.
    assert {"resume.parse", "evaluation.synthesis", "resume.embed"} <= found
    for purpose in sorted(found):
        route_for(purpose)


@pytest.mark.parametrize(
    ("setting", "provider"),
    [
        # In `dev`, OpenAI would read Gemini's model names (HV_LLM_MODEL_*).
        ("screening_provider", "openai"),
        ("interview_provider", "openai"),
    ],
)
def test_a_route_refuses_a_provider_it_cannot_use(setting: str, provider: str) -> None:
    with pytest.raises(ValidationError, match=setting):
        AiSettings(**{setting: provider})
