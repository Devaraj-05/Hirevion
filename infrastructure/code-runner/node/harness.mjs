// Runs one candidate's JavaScript or TypeScript function on the inputs it is given (ADR-0141).
// It is inside the sandbox with hostile code, so it is never told the expected answers; what it
// writes is untrusted outside. stdin: one JSON object. stdout: `<nonce> <case> <word> <json>`.
import fs from "node:fs";
import { createRequire, stripTypeScriptTypes } from "node:module";
import vm from "node:vm";

const VALUE_MAX = 1_000_000;
const ERROR_MAX = 500;
const doc = JSON.parse(fs.readFileSync(0, "utf8"));
const { nonce } = doc;

function say(which, word, body) {
  let data = Buffer.from(`\n${nonce} ${which} ${word} ${JSON.stringify(body ?? null)}\n`);
  while (data.length > 0) {
    try {
      data = data.subarray(fs.writeSync(1, data));
    } catch (error) {
      if (error.code !== "EAGAIN") throw error;
    }
  }
}

// The candidate's own prints go to stderr.
process.stdout.write = process.stderr.write.bind(process.stderr);

const fold = (name) => name.replaceAll("_", "").toLowerCase();
const records = Object.fromEntries(doc.records ?? []);

function told(error) {
  if (!(error instanceof Error) && !error?.stack) return String(error).slice(0, ERROR_MAX);
  const at = /solution\.js:(\d+)/.exec(String(error.stack));
  return `${error.name}: ${error.message}${at ? ` (line ${at[1]})` : ""}`.slice(0, ERROR_MAX);
}

function given(value, kind) {
  if (value === null || value === undefined) return null;
  if (kind.kind === "list") return value.map((item) => given(item, kind.of[0]));
  if (kind.kind === "map")
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, given(v, kind.of[1])]));
  if (kind.kind === "record")
    return Object.fromEntries(
      records[kind.record].map(([name, own, inner]) => [own, given(value[name], inner)]),
    );
  return value;
}

const fields = new Map(
  Object.values(records).flatMap((list) => list.map(([name, own]) => [own, name])),
);

function shown(value, depth = 0) {
  if (depth > 20) throw new Error("the result is nested too deeply");
  if (value === undefined || value === null) return null;
  if (typeof value === "bigint") return Number(value);
  if (typeof value === "number") return Number.isFinite(value) ? value : String(value);
  if (typeof value !== "object") return typeof value === "function" ? "function" : value;
  if (Array.isArray(value) || value instanceof Set)
    return Array.from(value, (item) => shown(item, depth + 1));
  const pairs = value instanceof Map ? [...value] : Object.entries(value);
  return Object.fromEntries(
    pairs.map(([key, item]) => [fields.get(key) ?? String(key), shown(item, depth + 1)]),
  );
}

function theFunction(code) {
  const names = [...code.matchAll(/(?:function\s*\*?\s*|(?:const|let|var)\s+)([A-Za-z_$][\w$]*)/g)];
  const own = [...new Set(names.map((found) => found[1]))].filter((name) => /^[\w$]+$/.test(name));
  const read = (name) => {
    try {
      const found = vm.runInThisContext(`typeof ${name} === "function" ? ${name} : undefined`);
      return typeof found === "function" ? found : null;
    } catch {
      return null;
    }
  };
  const wanted = read(doc.function);
  if (wanted) return [wanted, false];
  const same = own.find((name) => fold(name) === fold(doc.function) && read(name));
  if (same) return [read(same), false];
  const functions = own.map(read).filter(Boolean);
  // Another name for the one function there is isn't a wrong answer.
  return functions.length === 1 ? [functions[0], true] : [null, false];
}

let source = doc.code;
try {
  if (doc.language === "typescript") {
    source = stripTypeScriptTypes(source, { mode: "transform" });
  }
  source = source.replace(
    /^(\s*)export\s+(default\s+)?(?=(async|function|class|const|let|var)\b)/gm,
    "$1",
  );
  source = source.replace(/^\s*export\s*(\{[^}]*\}|default\s+\w+)\s*;?\s*$/gm, "");
  globalThis.module = { exports: {} };
  globalThis.exports = globalThis.module.exports;
  globalThis.require = createRequire("/tmp/solution.js");
  new vm.Script(source, { filename: "solution.js" });
} catch (error) {
  say(-1, "compile", told(error));
  process.exit(0);
}
say(-1, "loading", null);
try {
  vm.runInThisContext(source, { filename: "solution.js" });
} catch (error) {
  say(-1, "load", told(error));
  process.exit(0);
}
const [solve, renamed] = theFunction(source);
if (solve === null) {
  say(-1, "missing", `There is no function named ${doc.function}`);
  process.exit(0);
}
say(-1, "ready", { renamed });
for (const [which, args] of doc.cases) {
  try {
    const values = args.map((value, i) => given(value, doc.parameters[i][1]));
    const started = performance.now();
    let value = await solve(...values);
    if (doc.returns.kind === "none") value = values[0];
    const body = { ms: Math.round(performance.now() - started), value: shown(value) };
    if (JSON.stringify(body).length > VALUE_MAX) say(which, "error", "The result is too long");
    else say(which, "ok", body);
  } catch (error) {
    say(which, "error", told(error));
  }
}
process.exit(0);
