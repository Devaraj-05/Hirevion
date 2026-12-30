"""What the sandbox is given for each language (ADR-0141): the inputs, and for a compiled
language the small program that reads them, calls the candidate's function and writes out what it
returned.

Python, SQL, JavaScript and TypeScript get one JSON object; their harness is in the image. Java,
C++, C# and Go get a generated driver and a line of plain tokens for each test, so no JSON library
is needed: a number as it is, `1` or `0`, `s` and the text's bytes in hex, a list or map as its
length and then its items, a record as its fields in order.
"""

# ruff: noqa: E501 (the generated programs' own lines)
from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from hirevion_core.coding.sandbox.jobs import Job
from hirevion_core.coding.starters import (
    Plan,
    Record,
    Type,
    field_name,
    function_name,
    plan_of,
    sql_name,
    type_name,
)

TOKENS_MAX = 2_000_000


@dataclass(frozen=True, slots=True)
class Machine:
    """The image a language runs in, and its limits."""

    image: str
    memory_mb: int
    start_seconds: float
    """How long compiling and starting may take."""
    executes_tmp: bool = False
    """The compiled program is started from the scratch folder."""


MACHINES: dict[str, Machine] = {
    "python": Machine("python", 256, 25),
    "sql": Machine("python", 256, 25),
    "javascript": Machine("node", 320, 25),
    "typescript": Machine("node", 320, 25),
    "java": Machine("java", 640, 60),
    "cpp": Machine("cpp", 512, 60, executes_tmp=True),
    "go": Machine("go", 512, 60, executes_tmp=True),
    "csharp": Machine("csharp", 640, 60),
}
COMPILED = frozenset({"java", "cpp", "go", "csharp"})


# Tokens


def tokens(value: Any, kind: Type, plan: Plan) -> Iterator[str]:
    word = kind.kind
    if word == "string":
        yield "s" + str(value).encode("utf-8").hex()
    elif word == "bool":
        yield "1" if value else "0"
    elif word == "float":
        yield repr(float(value))
    elif word == "int":
        yield str(int(value))
    elif word == "list":
        yield str(len(value))
        for item in value:
            yield from tokens(item, kind.of[0], plan)
    elif word == "map":
        yield str(len(value))
        for key, item in value.items():
            yield from tokens(key, kind.of[0], plan)
            yield from tokens(item, kind.of[1], plan)
    else:
        for name, inner in dict(plan.records)[kind.record]:
            yield from tokens(value[name], inner, plan)


def read_tokens(text: str, kind: Type, plan: Plan) -> Any:
    """A compiled program's answer as a value. Raises ValueError for anything else: the text
    comes out of the sandbox."""
    parts = text.split()
    if len(parts) > TOKENS_MAX:
        raise ValueError("the result is too long")
    at = 0

    def take() -> str:
        nonlocal at
        if at >= len(parts):
            raise ValueError("the result is cut short")
        at += 1
        return parts[at - 1]

    def length() -> int:
        count = int(take())
        if not 0 <= count <= len(parts):
            raise ValueError("a wrong length")
        return count

    def read(kind: Type) -> Any:
        word = kind.kind
        if word == "string":
            token = take()
            if not token.startswith("s"):
                raise ValueError("not a text")
            return bytes.fromhex(token[1:]).decode("utf-8", "replace")
        if word == "bool":
            return take() == "1"
        if word == "int":
            return int(take())
        if word == "float":
            number = float(take().replace("Infinity", "inf"))
            return number if number == number and abs(number) != float("inf") else str(number)
        if word == "list":
            return [read(kind.of[0]) for _ in range(length())]
        if word == "map":
            return {str(read(kind.of[0])): read(kind.of[1]) for _ in range(length())}
        return {name: read(inner) for name, inner in dict(plan.records)[kind.record]}

    value = read(kind)
    if at != len(parts):
        raise ValueError("more than a result")
    return value


def result_type(plan: Plan) -> Type | None:
    """What a test looks at: what the function returns, or for one that returns nothing its
    first argument, which it was asked to change."""
    if plan.returns.kind != "none":
        return plan.returns
    return plan.parameters[0][1] if plan.parameters else None


# The drivers

Write = Callable[[Type], str]


class _Names:
    """A reader and a writer function for every type the driver meets, each made once."""

    def __init__(self) -> None:
        self.known: dict[Type, int] = {}
        self.order: list[Type] = []

    def of(self, kind: Type) -> int:
        if kind not in self.known:
            self.known[kind] = len(self.known)
            self.order.append(kind)
        return self.known[kind]


def _java(plan: Plan) -> str:
    names = _Names()
    records = dict(plan.records)

    def shown(kind: Type) -> str:
        text = type_name(kind, "java")
        for record in records:
            text = re.sub(rf"\b{record}\b", f"Solution.{record}", text)
        return text

    calls = [f"r{names.of(kind)}()" for _, kind in plan.parameters]
    held = "\n".join(f"      var a{i} = {call};" for i, call in enumerate(calls))
    given = ", ".join(f"a{i}" for i in range(len(calls)))
    call = f"Solution.{function_name(plan, 'java')}({given})"
    out = result_type(plan)
    if plan.returns.kind == "none":
        body = f"{call};" + (f" w{names.of(out)}(a0);" if out else "")
    else:
        body = f"var got = {call}; w{names.of(plan.returns)}(got);"
    parts: list[str] = []
    for kind in _all(names, plan):
        n, t = names.of(kind), shown(kind)
        if kind.kind == "string":
            read = (
                "String h = next(); byte[] b = new byte[h.length() / 2]; "
                "for (int i = 0; i < b.length; i++) "
                "b[i] = (byte) Integer.parseInt(h.substring(1 + 2 * i, 3 + 2 * i), 16); "
                "return new String(b, java.nio.charset.StandardCharsets.UTF_8);"
            )
            write = (
                "sb.append(' ').append('s'); "
                "for (byte b : v.getBytes(java.nio.charset.StandardCharsets.UTF_8)) "
                'sb.append(String.format("%02x", b));'
            )
        elif kind.kind == "int":
            read, write = "return Integer.parseInt(next());", "sb.append(' ').append(v);"
        elif kind.kind == "float":
            read, write = "return Double.parseDouble(next());", "sb.append(' ').append(v);"
        elif kind.kind == "bool":
            read = 'return next().equals("1");'
            write = "sb.append(' ').append(v ? '1' : '0');"
        elif kind.kind == "list":
            inner = names.of(kind.of[0])
            read = (
                f"int n = Integer.parseInt(next()); {t} v = new ArrayList<>(n); "
                f"for (int i = 0; i < n; i++) v.add(r{inner}()); return v;"
            )
            write = f"sb.append(' ').append(v.size()); for (var x : v) w{inner}(x);"
        elif kind.kind == "map":
            key, item = names.of(kind.of[0]), names.of(kind.of[1])
            read = (
                f"int n = Integer.parseInt(next()); {t} v = new LinkedHashMap<>(); "
                f"for (int i = 0; i < n; i++) {{ var k = r{key}(); v.put(k, r{item}()); }} return v;"
            )
            write = (
                "sb.append(' ').append(v.size()); for (var e : v.entrySet()) "
                f"{{ w{key}(e.getKey()); w{item}(e.getValue()); }}"
            )
        else:
            fields = records[kind.record]
            reads = " ".join(
                f"var f{i} = r{names.of(inner)}();" for i, (_, inner) in enumerate(fields)
            )
            read = f"{reads} return new {t}({', '.join(f'f{i}' for i in range(len(fields)))});"
            write = " ".join(
                f"w{names.of(inner)}(v.{field_name(name, 'java')}());" for name, inner in fields
            )
        parts.append(f"  static {t} r{n}() {{ {read} }}\n  static void w{n}({t} v) {{ {write} }}")
    return f"""import java.io.*;
import java.util.*;

class Main {{
  static StringTokenizer st;
  static StringBuilder sb;
  static String next() {{ return st.nextToken(); }}
{chr(10).join(parts)}
  static String hex(String s) {{
    if (s.length() > 500) s = s.substring(0, 500);
    StringBuilder h = new StringBuilder("s");
    for (byte b : s.getBytes(java.nio.charset.StandardCharsets.UTF_8)) h.append(String.format("%02x", b));
    return h.toString();
  }}
  public static void main(String[] argv) throws Exception {{
    PrintStream out = System.out;
    System.setOut(System.err);
    String nonce = argv[0];
    BufferedReader in = new BufferedReader(new InputStreamReader(System.in));
    out.print("\\n" + nonce + " -1 ready\\n"); out.flush();
    String line;
    while ((line = in.readLine()) != null) {{
      st = new StringTokenizer(line);
      if (!st.hasMoreTokens()) continue;
      String id = next();
      sb = new StringBuilder();
      String word = "tok";
      try {{
{held}
        {body}
      }} catch (Throwable e) {{
        word = "err";
        String where = "";
        for (StackTraceElement at : e.getStackTrace())
          if ("Solution.java".equals(at.getFileName())) {{ where = " (line " + at.getLineNumber() + ")"; break; }}
        sb = new StringBuilder(" " + hex(e.getClass().getSimpleName() + ": " + e.getMessage() + where));
      }}
      out.print("\\n" + nonce + " " + id + " " + word + sb + "\\n"); out.flush();
    }}
    System.exit(0);
  }}
}}
"""


def _all(names: _Names, plan: Plan) -> Iterator[Type]:
    """Every type the driver needs, including those inside others (found as it goes)."""
    records = dict(plan.records)
    at = 0
    while at < len(names.order):
        kind = names.order[at]
        for inner in kind.of:
            names.of(inner)
        if kind.kind == "record":
            for _, inner in records[kind.record]:
                names.of(inner)
        yield kind
        at += 1


def _cpp(plan: Plan) -> str:
    names = _Names()
    records = dict(plan.records)

    def shown(kind: Type) -> str:
        return type_name(kind, "cpp")

    held = "\n".join(
        f"      {shown(kind)} a{i} = r{names.of(kind)}();"
        for i, (_, kind) in enumerate(plan.parameters)
    )
    given = ", ".join(f"a{i}" for i in range(len(plan.parameters)))
    call = f"{function_name(plan, 'cpp')}({given})"
    out = result_type(plan)
    if plan.returns.kind == "none":
        body = f"{call};" + (f" w{names.of(out)}(a0);" if out else "")
    else:
        body = f"{shown(plan.returns)} got = {call}; w{names.of(plan.returns)}(got);"
    heads: list[str] = []
    parts: list[str] = []
    for kind in _all(names, plan):
        n, t = names.of(kind), shown(kind)
        if kind.kind == "string":
            read = (
                "std::string h = next_(), v; for (size_t i = 1; i + 1 < h.size(); i += 2) "
                "v += (char)std::stoi(h.substr(i, 2), nullptr, 16); return v;"
            )
            write = "out_ += ' '; out_ += hex_(v);"
        elif kind.kind == "int":
            read, write = "return std::stoi(next_());", "out_ += ' '; out_ += std::to_string(v);"
        elif kind.kind == "float":
            read = "return std::stod(next_());"
            write = 'char b[64]; std::snprintf(b, sizeof b, " %.17g", v); out_ += b;'
        elif kind.kind == "bool":
            read, write = 'return next_() == "1";', 'out_ += v ? " 1" : " 0";'
        elif kind.kind == "list":
            inner = names.of(kind.of[0])
            read = (
                f"int n = std::stoi(next_()); {t} v; v.reserve(n); "
                f"for (int i = 0; i < n; i++) v.push_back(r{inner}()); return v;"
            )
            write = (
                "out_ += ' '; out_ += std::to_string(v.size()); "
                f"for (size_t i = 0; i < v.size(); i++) w{inner}(v[i]);"
            )
        elif kind.kind == "map":
            key, item = names.of(kind.of[0]), names.of(kind.of[1])
            read = (
                f"int n = std::stoi(next_()); {t} v; for (int i = 0; i < n; i++) "
                f"{{ auto k = r{key}(); v[k] = r{item}(); }} return v;"
            )
            write = (
                "out_ += ' '; out_ += std::to_string(v.size()); "
                f"for (const auto& e : v) {{ w{key}(e.first); w{item}(e.second); }}"
            )
        else:
            fields = records[kind.record]
            reads = " ".join(
                f"v.{field_name(name, 'cpp')} = r{names.of(inner)}();" for name, inner in fields
            )
            read = f"{t} v; {reads} return v;"
            write = " ".join(
                f"w{names.of(inner)}(v.{field_name(name, 'cpp')});" for name, inner in fields
            )
        heads.append(f"static {t} r{n}(); static void w{n}(const {t}& v);")
        parts.append(
            f"static {t} r{n}() {{ {read} }}\nstatic void w{n}(const {t}& v) {{ {write} }}"
        )
    return f"""#include <algorithm>
#include <climits>
#include <cmath>
#include <cstdio>
#include <functional>
#include <iostream>
#include <map>
#include <numeric>
#include <optional>
#include <queue>
#include <set>
#include <sstream>
#include <stack>
#include <stdexcept>
#include <unistd.h>
#include <unordered_set>
#define main candidate_main
#include "solution.cpp"
#undef main

static std::istringstream line_;
static std::string out_;
static std::string next_() {{ std::string t; if (!(line_ >> t)) throw std::runtime_error("input"); return t; }}
static std::string hex_(const std::string& s) {{
  static const char* d = "0123456789abcdef"; std::string h = "s";
  for (unsigned char c : s) {{ h += d[c >> 4]; h += d[c & 15]; }} return h;
}}
{chr(10).join(heads)}
{chr(10).join(parts)}
static void say_(int fd, const std::string& s) {{
  size_t at = 0; while (at < s.size()) {{ ssize_t n = write(fd, s.data() + at, s.size() - at); if (n <= 0) _exit(1); at += n; }}
}}
int main(int, char** argv) {{
  int real = dup(1); dup2(2, 1);
  std::string nonce = argv[1], text;
  say_(real, "\\n" + nonce + " -1 ready\\n");
  while (std::getline(std::cin, text)) {{
    line_.clear(); line_.str(text);
    std::string id, word = "tok"; if (!(line_ >> id)) continue;
    out_.clear();
    try {{
{held}
      {body}
    }} catch (const std::exception& e) {{ word = "err"; out_ = " " + hex_(std::string(e.what()).substr(0, 500)); }}
    catch (...) {{ word = "err"; out_ = " " + hex_("an exception"); }}
    say_(real, "\\n" + nonce + " " + id + " " + word + out_ + "\\n");
  }}
  _exit(0);
}}
"""


def _csharp(plan: Plan) -> str:
    names = _Names()
    records = dict(plan.records)

    def shown(kind: Type) -> str:
        return type_name(kind, "csharp")

    held = "\n".join(
        f"        var a{i} = R{names.of(kind)}();" for i, (_, kind) in enumerate(plan.parameters)
    )
    given = ", ".join(f"a{i}" for i in range(len(plan.parameters)))
    call = f"Solution.{function_name(plan, 'csharp')}({given})"
    out = result_type(plan)
    if plan.returns.kind == "none":
        body = f"{call};" + (f" W{names.of(out)}(a0);" if out else "")
    else:
        body = f"{shown(plan.returns)} got = {call}; W{names.of(plan.returns)}(got);"
    parts: list[str] = []
    for kind in _all(names, plan):
        n, t = names.of(kind), shown(kind)
        if kind.kind == "string":
            read = "return Encoding.UTF8.GetString(Convert.FromHexString(Next().Substring(1)));"
            write = "sb.Append(' ').Append(Hex(v));"
        elif kind.kind == "int":
            read, write = (
                "return int.Parse(Next(), inv);",
                "sb.Append(' ').Append(v.ToString(inv));",
            )
        elif kind.kind == "float":
            read = "return double.Parse(Next(), inv);"
            write = "sb.Append(' ').Append(v.ToString(\"R\", inv));"
        elif kind.kind == "bool":
            read, write = 'return Next() == "1";', 'sb.Append(v ? " 1" : " 0");'
        elif kind.kind == "list":
            inner = names.of(kind.of[0])
            read = (
                f"int n = int.Parse(Next(), inv); var v = new {t}(n); "
                f"for (int i = 0; i < n; i++) v.Add(R{inner}()); return v;"
            )
            write = f"sb.Append(' ').Append(v.Count); foreach (var x in v) W{inner}(x);"
        elif kind.kind == "map":
            key, item = names.of(kind.of[0]), names.of(kind.of[1])
            read = (
                f"int n = int.Parse(Next(), inv); var v = new {t}(); "
                f"for (int i = 0; i < n; i++) {{ var k = R{key}(); v[k] = R{item}(); }} return v;"
            )
            write = (
                "sb.Append(' ').Append(v.Count); "
                f"foreach (var e in v) {{ W{key}(e.Key); W{item}(e.Value); }}"
            )
        else:
            fields = records[kind.record]
            reads = " ".join(
                f"var f{i} = R{names.of(inner)}();" for i, (_, inner) in enumerate(fields)
            )
            read = f"{reads} return new {t}({', '.join(f'f{i}' for i in range(len(fields)))});"
            write = " ".join(
                f"W{names.of(inner)}(v.{field_name(name, 'csharp')});" for name, inner in fields
            )
        parts.append(f"  static {t} R{n}() {{ {read} }}\n  static void W{n}({t} v) {{ {write} }}")
    return f"""using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

static class SandboxMain {{
  static readonly CultureInfo inv = CultureInfo.InvariantCulture;
  static string[] parts = Array.Empty<string>();
  static int at;
  static StringBuilder sb = new StringBuilder();
  static string Next() => parts[at++];
  static string Hex(string s) => "s" + Convert.ToHexString(Encoding.UTF8.GetBytes(s)).ToLowerInvariant();
{chr(10).join(parts)}
  static void Main(string[] argv) {{
    var real = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false));
    Console.SetOut(Console.Error);
    var input = new StreamReader(Console.OpenStandardInput());
    real.Write("\\n" + argv[0] + " -1 ready\\n"); real.Flush();
    string? line;
    while ((line = input.ReadLine()) != null) {{
      parts = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
      if (parts.Length == 0) continue;
      at = 0;
      string id = Next(), word = "tok";
      sb = new StringBuilder();
      try {{
{held}
        {body}
      }} catch (Exception e) {{
        word = "err";
        string m = e.GetType().Name + ": " + e.Message;
        sb = new StringBuilder(" " + Hex(m.Length > 500 ? m.Substring(0, 500) : m));
      }}
      real.Write("\\n" + argv[0] + " " + id + " " + word + sb + "\\n"); real.Flush();
    }}
    Environment.Exit(0);
  }}
}}
"""


def _go(plan: Plan) -> str:
    names = _Names()
    records = dict(plan.records)

    def shown(kind: Type) -> str:
        return type_name(kind, "go")

    held = "\n".join(
        f"\ta{i} := r{names.of(kind)}_()" for i, (_, kind) in enumerate(plan.parameters)
    )
    given = ", ".join(f"a{i}" for i in range(len(plan.parameters)))
    call = f"{function_name(plan, 'go')}({given})"
    out = result_type(plan)
    if plan.returns.kind == "none":
        body = call + (f"\n\tw{names.of(out)}_(a0)" if out else "")
    else:
        body = f"got := {call}\n\tw{names.of(plan.returns)}_(got)"
    parts: list[str] = []
    for kind in _all(names, plan):
        n, t = names.of(kind), shown(kind)
        if kind.kind == "string":
            read = "b, _ := hex_.DecodeString(next_()[1:]); return string(b)"
            write = 'sb_.WriteString(" s" + hex_.EncodeToString([]byte(v)))'
        elif kind.kind == "int":
            read = "n, _ := strconv_.Atoi(next_()); return n"
            write = 'sb_.WriteString(" " + strconv_.Itoa(v))'
        elif kind.kind == "float":
            read = "n, _ := strconv_.ParseFloat(next_(), 64); return n"
            write = "sb_.WriteString(\" \" + strconv_.FormatFloat(v, 'g', -1, 64))"
        elif kind.kind == "bool":
            read = 'return next_() == "1"'
            write = 'if v { sb_.WriteString(" 1") } else { sb_.WriteString(" 0") }'
        elif kind.kind == "list":
            inner = names.of(kind.of[0])
            read = (
                f"n, _ := strconv_.Atoi(next_()); v := make({t}, 0, n); "
                f"for i := 0; i < n; i++ {{ v = append(v, r{inner}_()) }}; return v"
            )
            write = (
                'sb_.WriteString(" " + strconv_.Itoa(len(v))); '
                f"for _, x := range v {{ w{inner}_(x) }}"
            )
        elif kind.kind == "map":
            key, item = names.of(kind.of[0]), names.of(kind.of[1])
            read = (
                f"n, _ := strconv_.Atoi(next_()); v := make({t}, n); "
                f"for i := 0; i < n; i++ {{ k := r{key}_(); v[k] = r{item}_() }}; return v"
            )
            write = (
                'sb_.WriteString(" " + strconv_.Itoa(len(v))); '
                f"for k, x := range v {{ w{key}_(k); w{item}_(x) }}"
            )
        else:
            fields = records[kind.record]
            reads = "; ".join(
                f"v.{field_name(name, 'go')} = r{names.of(inner)}_()" for name, inner in fields
            )
            read = f"var v {t}; {reads}; return v"
            write = "; ".join(
                f"w{names.of(inner)}_(v.{field_name(name, 'go')})" for name, inner in fields
            )
        parts.append(f"func r{n}_() {t} {{ {read} }}\nfunc w{n}_(v {t}) {{ {write} }}")
    return f"""package main

import (
\tbufio_ "bufio"
\thex_ "encoding/hex"
\tfmt_ "fmt"
\tos_ "os"
\tstrconv_ "strconv"
\tstrings_ "strings"
\tsyscall_ "syscall"
)

var parts_ []string
var at_ int
var sb_ strings_.Builder

var _ = strconv_.Itoa
var _ = hex_.EncodeToString

func next_() string {{ at_++; return parts_[at_-1] }}

{chr(10).join(parts)}

func one_() (word string) {{
\tword = "tok"
\tdefer func() {{
\t\tif e := recover(); e != nil {{
\t\t\tm := fmt_.Sprint(e)
\t\t\tif len(m) > 500 {{
\t\t\t\tm = m[:500]
\t\t\t}}
\t\t\tword = "err"
\t\t\tsb_.Reset()
\t\t\tsb_.WriteString(" s" + hex_.EncodeToString([]byte(m)))
\t\t}}
\t}}()
{held}
\t{body}
\treturn
}}

func main() {{
\tfd, _ := syscall_.Dup(1)
\tos_.Stdout = os_.Stderr
\treal := os_.NewFile(uintptr(fd), "out")
\tfmt_.Fprintf(real, "\\n%s -1 ready\\n", os_.Args[1])
\tin := bufio_.NewReaderSize(os_.Stdin, 1<<20)
\tfor {{
\t\tline, err := in.ReadString('\\n')
\t\tparts_ = strings_.Fields(line)
\t\tif len(parts_) > 0 {{
\t\t\tat_ = 1
\t\t\tid := parts_[0]
\t\t\tsb_.Reset()
\t\t\tword := one_()
\t\t\tfmt_.Fprintf(real, "\\n%s %s %s%s\\n", os_.Args[1], id, word, sb_.String())
\t\t}}
\t\tif err != nil {{
\t\t\tos_.Exit(0)
\t\t}}
\t}}
}}
"""


_DRIVERS: dict[str, Callable[[Plan], str]] = {
    "java": _java,
    "cpp": _cpp,
    "csharp": _csharp,
    "go": _go,
}


# What goes in


def _type_json(kind: Type) -> dict[str, Any]:
    body: dict[str, Any] = {"kind": kind.kind, "of": [_type_json(inner) for inner in kind.of]}
    if kind.record:
        body["record"] = kind.record
    return body


def _go_source(code: str) -> str:
    """The candidate's file as part of the driver's program: its package, and a `main` of its
    own under another name."""
    if re.search(r"^\s*package\s+\w+", code, re.MULTILINE):
        code = re.sub(r"^(\s*)package\s+\w+", r"\1package main", code, count=1, flags=re.MULTILINE)
    else:
        code = "package main\n" + code
    return re.sub(r"^func\s+main\s*\(", "func candidateMain(", code, flags=re.MULTILINE)


def _encoded(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def stdin_for(job: Job, nonce: str, cases: Sequence[tuple[int, list[Any]]]) -> bytes:
    """Everything the container is told. Raises `BadSignature` for a signature nothing can be
    written for."""
    if job.language == "sql" or job.signature is None:
        return json.dumps(
            {
                "nonce": nonce,
                "language": job.language,
                "code": job.code,
                "tables": [
                    [
                        sql_name(table.name),
                        [[sql_name(field.name), _column(field.type)] for field in table.fields],
                    ]
                    for table in job.tables
                ],
                "cases": [[index, _rows(args, job.tables)] for index, args in cases],
            }
        ).encode()
    plan = plan_of(job.signature)
    if job.language not in COMPILED:
        return json.dumps(
            {
                "nonce": nonce,
                "language": job.language,
                "code": job.code,
                "function": function_name(plan, job.language),
                "parameters": [[name, _type_json(kind)] for name, kind in plan.parameters],
                "returns": _type_json(plan.returns),
                "records": [
                    [
                        name,
                        [
                            [field, field_name(field, job.language), _type_json(kind)]
                            for field, kind in fields
                        ],
                    ]
                    for name, fields in plan.records
                ],
                "cases": [[index, args] for index, args in cases],
            }
        ).encode()
    code = _go_source(job.code) if job.language == "go" else job.code
    lines = [nonce, _encoded(code), _encoded(_DRIVERS[job.language](plan))]
    for index, args in cases:
        words = [str(index)]
        for value, (_, kind) in zip(args, plan.parameters, strict=True):
            words.extend(tokens(value, kind, plan))
        lines.append(" ".join(words))
    return ("\n".join(lines) + "\n").encode("ascii")


def _rows(args: Sequence[Any], tables: Sequence[Record]) -> dict[str, list[dict[str, Any]]]:
    """A query's test, with the tables and columns under the names the query uses."""
    given: dict[str, Any] = args[0] if args else {}
    return {
        sql_name(table.name): [
            {sql_name(str(column)): value for column, value in row.items()}
            for row in given.get(table.name) or []
        ]
        for table in tables
    }


def _column(kind: str) -> str:
    """A column's type in SQLite: whole numbers, other numbers, or text."""
    low = kind.strip().lower()
    if any(word in low for word in ("int", "serial", "bool")):
        return "INTEGER"
    if any(word in low for word in ("float", "double", "decimal", "numeric", "real", "number")):
        return "REAL"
    return "TEXT"
