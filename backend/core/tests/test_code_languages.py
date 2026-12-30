# ruff: noqa: E501  (the code of other languages, as their own formatters write it)
"""Every offered language in the real sandbox (ADR-0141): the same small task, written on the
starter code the candidate gets, with a record, a map, a string and decimals; code that throws;
and code that doesn't compile. A language whose image isn't there is skipped."""

from __future__ import annotations

from typing import Any

import pytest

from hirevion_core.coding.cases import same
from hirevion_core.coding.sandbox.docker import run_job
from hirevion_core.coding.sandbox.jobs import Job
from hirevion_core.coding.starters import Named, Record, Signature

from .test_code_sandbox import PRESENT, SETTINGS

pytestmark = pytest.mark.sandbox

TOTALS = Signature(
    function="totalByName",
    parameters=[
        Named(name="orders", type="list<Order>"),
        Named(name="rate", type="float"),
        Named(name="only", type="string"),
    ],
    returns="map<string,float>",
    records=[
        Record(
            name="Order",
            fields=[
                Named(name="name", type="string"),
                Named(name="amount", type="int"),
                Named(name="paid", type="bool"),
            ],
        )
    ],
)
SOLUTIONS = {
    "python": """from dataclasses import dataclass


@dataclass
class Order:
    name: str
    amount: int
    paid: bool


def total_by_name(orders: list[Order], rate: float, only: str) -> dict[str, float]:
    if only == "throw":
        raise ValueError("on purpose")
    totals = {}
    for order in orders:
        if order.paid and (not only or order.name == only):
            totals[order.name] = totals.get(order.name, 0) + order.amount * rate
    return totals
""",
    "javascript": """function totalByName(orders, rate, only) {
  if (only === "throw") throw new Error("on purpose");
  const totals = {};
  for (const order of orders) {
    if (order.paid && (!only || order.name === only)) {
      totals[order.name] = (totals[order.name] ?? 0) + order.amount * rate;
    }
  }
  return totals;
}
""",
    "typescript": """interface Order {
  name: string;
  amount: number;
  paid: boolean;
}

function totalByName(orders: Order[], rate: number, only: string): Record<string, number> {
  if (only === "throw") throw new Error("on purpose");
  const totals: Record<string, number> = {};
  for (const order of orders) {
    if (order.paid && (!only || order.name === only)) {
      totals[order.name] = (totals[order.name] ?? 0) + order.amount * rate;
    }
  }
  return totals;
}
""",
    "java": """import java.util.*;

class Solution {
    record Order(String name, int amount, boolean paid) {}

    static Map<String, Double> totalByName(List<Order> orders, double rate, String only) {
        if (only.equals("throw")) throw new IllegalStateException("on purpose");
        Map<String, Double> totals = new HashMap<>();
        for (Order order : orders) {
            if (order.paid() && (only.isEmpty() || order.name().equals(only))) {
                totals.merge(order.name(), order.amount() * rate, Double::sum);
            }
        }
        return totals;
    }
}
""",
    "cpp": """#include <stdexcept>
#include <string>
#include <unordered_map>
#include <vector>

struct Order {
    std::string name;
    int amount;
    bool paid;
};

std::unordered_map<std::string, double> totalByName(const std::vector<Order>& orders, double rate, const std::string& only) {
    if (only == "throw") throw std::runtime_error("on purpose");
    std::unordered_map<std::string, double> totals;
    for (const auto& order : orders) {
        if (order.paid && (only.empty() || order.name == only)) totals[order.name] += order.amount * rate;
    }
    return totals;
}
""",
    "csharp": """using System;
using System.Collections.Generic;

record Order(string Name, int Amount, bool Paid);

static class Solution
{
    public static Dictionary<string, double> TotalByName(List<Order> orders, double rate, string only)
    {
        if (only == "throw") throw new InvalidOperationException("on purpose");
        var totals = new Dictionary<string, double>();
        foreach (var order in orders)
        {
            if (!order.Paid || (only != "" && order.Name != only)) continue;
            totals[order.Name] = totals.GetValueOrDefault(order.Name) + order.Amount * rate;
        }
        return totals;
    }
}
""",
    "go": """package solution

type Order struct {
\tName   string
\tAmount int
\tPaid   bool
}

func totalByName(orders []Order, rate float64, only string) map[string]float64 {
\tif only == "throw" {
\t\tpanic("on purpose")
\t}
\ttotals := map[string]float64{}
\tfor _, order := range orders {
\t\tif order.Paid && (only == "" || order.Name == only) {
\t\t\ttotals[order.Name] += float64(order.Amount) * rate
\t\t}
\t}
\treturn totals
}
""",
}  # fmt: skip
ORDERS = [
    {"name": 'Zoë "Z"', "amount": 10, "paid": True},
    {"name": "Lin", "amount": 3, "paid": True},
    {"name": "Lin", "amount": 4, "paid": True},
    {"name": "Ana\n", "amount": 9, "paid": False},
]


def job(language: str, code: str, cases: list[list[Any]]) -> Job:
    return Job(id="t", language=language, code=code, signature=TOTALS, cases=cases, case_ms=3_000)


@pytest.mark.parametrize("language", sorted(SOLUTIONS))
def test_a_language_runs_the_candidates_code_on_real_values(language: str) -> None:
    if language not in PRESENT:
        pytest.skip(f"there is no image for {language}")
    result = run_job(
        SETTINGS,
        job(
            language,
            SOLUTIONS[language],
            [[ORDERS, 1.5, ""], [ORDERS, 1, "Lin"], [ORDERS, 1.5, "throw"], [[], 0.5, ""]],
        ),
    )
    assert result.status == "ran", (result.reason, result.error)
    every, one, threw, none = result.cases
    assert same(every.value, {'Zoë "Z"': 15.0, "Lin": 10.5}), every
    assert same(one.value, {"Lin": 7}), one
    # An error costs its own test and says what it was; the next test still runs.
    assert threw.status == "error" and "on purpose" in threw.error, threw
    assert none.status == "ok" and same(none.value, {}), none


@pytest.mark.parametrize("language", sorted(SOLUTIONS))
def test_code_that_does_not_compile_is_said_in_the_compilers_words(language: str) -> None:
    if language not in PRESENT:
        pytest.skip(f"there is no image for {language}")
    broken = SOLUTIONS[language] + "\n}}} (\n"
    result = run_job(SETTINGS, job(language, broken, [[ORDERS, 1.5, ""]]))
    assert result.status == "compile_error" and result.error, result
    assert "/opt/" not in result.error
