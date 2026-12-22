"""Starter code in every language (C9, ADR-0108): one signature, written out so that it compiles as
it stands and names the same function everywhere; and the languages that suit a question."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from hirevion_core.coding.languages import is_query, names, offer, skill_languages, suited
from hirevion_core.coding.starters import (
    BadSignature,
    Named,
    Record,
    Signature,
    parse_type,
    query_starter,
    starters,
)
from hirevion_core.models.coding import CODING_LANGUAGES

ORDERS = Signature(
    function="total_by_customer",
    parameters=[
        Named(name="orders", type="list<Order>"),
        Named(name="min_amount", type="float"),
        Named(name="class", type="string"),
    ],
    returns="map<string, list<int>>",
    records=[
        Record(
            name="order",
            fields=[
                Named(name="order_id", type="int"),
                Named(name="customer", type="string"),
                Named(name="amount", type="float"),
                Named(name="hash_code", type="bool"),
                Named(name="tags", type="list<string>"),
            ],
        )
    ],
)
SIGNATURES = [
    ORDERS,
    Signature(
        function="mergeIntervals",
        parameters=[Named(name="rows", type="list<list<int>>")],
        returns="list<list<int>>",
    ),
    Signature(function="log", parameters=[Named(name="value", type="float")], returns="float"),
    Signature(function="refresh", parameters=[], returns="none"),
    Signature(
        function="is_valid", parameters=[Named(name="text", type="string")], returns="boolean"
    ),
]


def test_every_language_gets_the_same_function() -> None:
    written = starters(ORDERS, CODING_LANGUAGES)
    assert set(written) == set(CODING_LANGUAGES) - {"sql"}
    assert written["python"] == (
        "from dataclasses import dataclass\n\n\n@dataclass\nclass Order:\n    order_id: int\n"
        "    customer: str\n    amount: float\n    hash_code: bool\n    tags: list[str]\n\n\n"
        "def total_by_customer(orders: list[Order], min_amount: float, class_: str)"
        " -> dict[str, list[int]]:\n    # Write your code here\n    pass\n"
    )
    assert (
        "static Map<String, List<Integer>> totalByCustomer"
        "(List<Order> orders, double minAmount, String class_) {" in written["java"]
    )
    assert "record Order(int orderId, String customer, double amount," in written["java"]
    assert (
        "public static Dictionary<string, List<int>> TotalByCustomer"
        "(List<Order> orders, double minAmount, string class_)" in written["csharp"]
    )
    assert (
        "std::unordered_map<std::string, std::vector<int>> totalByCustomer"
        "(const std::vector<Order>& orders, double minAmount, const std::string& class_) {"
        in written["cpp"]
    )
    assert (
        "func totalByCustomer(orders []Order, minAmount float64, class_ string) map[string][]int {"
        in written["go"]
    )
    assert "function totalByCustomer(orders, minAmount, class_) {" in written["javascript"]
    assert "@typedef {{ orderId: number, customer: string," in written["javascript"]
    assert (
        "function totalByCustomer(orders: Order[], minAmount: number, class_: string): "
        "Record<string, number[]> {" in written["typescript"]
    )


def test_a_starter_holds_no_solution() -> None:
    for signature in SIGNATURES:
        for language, code in starters(signature, CODING_LANGUAGES).items():
            assert code.count("Write your code here") == 1, language


@pytest.mark.parametrize(
    "change",
    [
        {"function": "2fast"},
        {"function": "drop table"},
        {"returns": "tree<int>"},
        {"returns": "list<int"},
        {"returns": "map<float, int>"},
        {"returns": "list<none>"},
        {"parameters": [Named(name="a", type="int"), Named(name="A", type="int")]},
        {"parameters": [Named(name="a", type="none")]},
        {"parameters": [Named(name="a", type="Missing")]},
        {"records": [Record(name="String", fields=[Named(name="a", type="int")])]},
        {"records": [Record(name="Row", fields=[])]},
        {"function": "row", "records": [Record(name="Row", fields=[Named(name="a", type="int")])]},
        {"parameters": [Named(name="solve", type="int")]},
    ],
)
def test_a_signature_no_language_can_hold_is_refused(change: dict[str, object]) -> None:
    good = Signature(function="solve", parameters=[Named(name="n", type="int")], returns="int")
    assert starters(good, ["java"])
    with pytest.raises(BadSignature):
        starters(good.model_copy(update=change), ["java"])


def test_types_are_read_whatever_the_model_calls_them() -> None:
    assert parse_type("List< String >", []) == parse_type("list<string>", [])
    assert parse_type("order", ["Order"]).record == "Order"
    assert parse_type("number", []).kind == "float" and parse_type("void", []).kind == "none"


def test_a_query_starts_from_its_tables() -> None:
    orders = Record(
        name="orders", fields=[Named(name="id", type="int"), Named(name="paidAt", type="date")]
    )
    assert query_starter([orders]) == "-- orders(id int, paid_at date)\n-- Write your query here\n"
    assert query_starter([]) == "-- Write your query here\n"


def _run(command: list[str], cwd: Path) -> None:
    done = subprocess.run(  # noqa: S603 - the compilers named above, on code written here
        command, cwd=cwd, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stdout + done.stderr


# Where a language's own compiler is installed, it has the last word. (A developer's PC may have
# none of them; the wording is asserted above either way.)
COMPILERS = {
    "python": ("solution.py", [sys.executable, "-m", "py_compile", "solution.py"]),
    "javascript": ("solution.js", ["node", "--check", "solution.js"]),
    "java": ("Solution.java", ["javac", "-encoding", "UTF-8", "Solution.java"]),
    "cpp": ("solution.cpp", ["g++", "-std=c++17", "-Wall", "-c", "solution.cpp"]),
    "go": ("solution.go", ["go", "vet", "solution.go"]),
}


@pytest.mark.parametrize("language", list(COMPILERS))
def test_the_starter_compiles_as_it_stands(language: str, tmp_path: Path) -> None:
    filename, command = COMPILERS[language]
    program = shutil.which(command[0])
    if program is None:
        pytest.skip(f"{command[0]} isn't installed here")
    for number, signature in enumerate(SIGNATURES):
        place = tmp_path / str(number)
        place.mkdir()
        code = starters(signature, [language])[language]
        (place / filename).write_text(code, encoding="utf-8", newline="\n")
        _run([program, *command[1:]], place)


# Which languages suit a question


def test_a_query_is_offered_in_sql_and_a_function_in_the_others() -> None:
    query = "Write a query that returns each customer's total for last month."
    function = "Write merge_intervals(rows) that merges overlapping pairs."
    every = list(CODING_LANGUAGES)
    assert is_query(query, "Python") and not is_query(function, "PostgreSQL")
    assert suited(every, text=query, skill="Data modelling") == ["sql"]
    assert suited(["python", "sql"], text=function, skill="PostgreSQL") == ["python"]
    assert suited(["go", "sql", "cobol"], text=function) == ["go"]
    assert suited(["go", "java"], text=query) == []  # nothing chosen suits it
    assert "sql" not in suited(every, text=function, skill="Algorithms")


def test_a_skill_with_its_own_language_is_asked_in_it() -> None:
    function = "Write a function that validates an order."
    assert suited(["python", "java", "go"], text=function, skill="Spring Boot") == ["java"]
    assert suited(["python", "csharp"], text=function, skill="ASP.NET Core") == ["csharp"]
    assert skill_languages("golang") == ("go",) and skill_languages("c++") == ("cpp",)
    # The recruiter's choice stands when it leaves the skill's own language out.
    assert suited(["python"], text=function, skill="Spring Boot") == ["python"]


def test_the_offer_is_the_questions_languages_that_were_chosen() -> None:
    assert offer(["python", "java"], ["java", "go"]) == ["java"]
    assert offer(["python"], ["java"]) == ["python"]  # it can't be answered in another
    assert offer([], ["python", "sql"], text="Write a query that lists orders") == ["sql"]
    assert offer([], [], text="Write a query that lists orders") == ["sql"]
    assert offer(["cobol"], []) == list(CODING_LANGUAGES)


def test_languages_are_named_as_people_read_them() -> None:
    assert names(["python", "csharp", "cpp"]) == "Python, C# and C++"
    assert names(["go"]) == "Go" and names([]) == ""
