"use client";

import { Badge, TableScroll } from "@hirevion/ui";
import { useTranslations } from "next-intl";
import type { EvaluationBody } from "@/interviews/evaluation-api";

export type CodingQuestion = NonNullable<EvaluationBody["coding"]["questions"]>[number];
type Results = NonNullable<CodingQuestion["tests"]>;

const TONES = {
  correct: "success",
  partially_correct: "warning",
  incorrect: "danger",
  not_enough: "neutral",
} as const;

/** Correct, partially correct or incorrect, with the reason (Q14): the first thing to read about
 * a coding answer. An evaluation from before there was a verdict shows none. */
export function CodingVerdicts({ questions }: { questions: readonly CodingQuestion[] }) {
  const t = useTranslations("evaluation.coding");
  const judged = questions.filter((question) => question.verdict);
  if (judged.length === 0) return null;
  return (
    <ul className="grid gap-3">
      {questions.map((question, index) =>
        question.verdict ? (
          <li key={question.question_id} className="grid gap-1">
            {questions.length > 1 ? (
              <span className="text-muted-foreground text-xs">
                {t("question", { number: index + 1 })}
              </span>
            ) : null}
            <Verdict question={question} verdict={question.verdict} />
          </li>
        ) : null,
      )}
    </ul>
  );
}

function Verdict({
  question,
  verdict,
}: {
  question: CodingQuestion;
  verdict: NonNullable<CodingQuestion["verdict"]>;
}) {
  const t = useTranslations("evaluation.coding");
  const counted = verdict.code === "repaired" ? question.repair?.tests : question.tests;
  const key = `verdictWhy.${verdict.code}` as "verdictWhy.all_passed";
  return (
    <p className="flex flex-wrap items-center gap-2 text-sm">
      <Badge tone={TONES[verdict.result]}>{t(`verdicts.${verdict.result}`)}</Badge>
      <span>
        {t.has(key)
          ? t(key, { passed: counted?.passed ?? 0, total: counted?.total ?? 0 })
          : verdict.reason}
      </span>
    </p>
  );
}

/** How the code did on the question's tests (Q79). When it wasn't run it says why, and that this
 * says nothing about the candidate. */
export function CodingTests({ question }: { question: CodingQuestion }) {
  const t = useTranslations("evaluation.coding.tests");
  const tests = question.tests;
  if (!tests) return null;
  if (tests.status === "not_run") {
    const key = `notRun.${tests.reason}` as "notRun.no_tests";
    return <p className="text-muted-foreground">{t.has(key) ? t(key) : t("notRun.runner_away")}</p>;
  }
  const { repair } = question;
  return (
    <div className="grid gap-3">
      <h4 className="font-medium">{t("title")}</h4>
      {tests.status === "compile_error" ? (
        <div className="grid gap-1">
          <p>{t("doesNotRun")}</p>
          {tests.error ? <Output>{tests.error}</Output> : null}
        </div>
      ) : (
        <ResultTable results={tests} caption={t("caption")} />
      )}
      {tests.renamed ? <p className="text-muted-foreground">{t("renamed")}</p> : null}
      {repair ? (
        <div className="grid gap-2 rounded-md border border-separator p-3">
          <p className="font-medium">{t("repairTitle")}</p>
          <p className="text-muted-foreground">
            {t("repairNote")} {repair.note}
          </p>
          <Output>{repair.code}</Output>
          {repair.tests?.status === "ran" ? (
            <ResultTable results={repair.tests} caption={t("repairCaption")} />
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function Output({ children }: { children: string }) {
  return (
    <pre className="max-h-64 overflow-auto rounded-md bg-muted p-3 font-mono text-xs">
      {children}
    </pre>
  );
}

/** The tests, the failed ones first: they are what the reader looks for. */
function ResultTable({ results, caption }: { results: Results; caption: string }) {
  const t = useTranslations("evaluation.coding.tests");
  const cases = results.cases ?? [];
  const sorted = [
    ...cases.filter((one) => one.status !== "passed"),
    ...cases.filter((one) => one.status === "passed"),
  ];
  return (
    <TableScroll label={caption}>
      <table className="w-full text-left">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-separator border-b text-muted-foreground text-xs">
            <th scope="col" className="h-9 pr-4 font-medium">
              {t("test")}
            </th>
            <th scope="col" className="h-9 px-4 font-medium">
              {t("result")}
            </th>
            <th scope="col" className="h-9 pl-4 font-medium">
              {t("details")}
            </th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((one) => (
            <tr key={one.name} className="border-separator border-b align-top last:border-b-0">
              <th scope="row" className="py-2.5 pr-4 font-normal">
                {one.name}
                <span className="block text-muted-foreground text-xs">
                  {t(`kinds.${one.kind}`)}
                </span>
              </th>
              <td className="whitespace-nowrap px-4 py-2.5">
                <Badge tone={one.status === "passed" ? "success" : "danger"}>
                  {t(`statuses.${one.status}`)}
                </Badge>
              </td>
              <td className="py-2.5 pl-4 text-xs">
                <Detail label={t("given")} value={one.args} />
                <Detail label={t("wanted")} value={one.expected} />
                <Detail label={t("gave")} value={one.got || one.error} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

function Detail({ label, value }: { label: string; value: string | undefined }) {
  if (!value) return null;
  return (
    <p>
      <span className="text-muted-foreground">{label}</span>{" "}
      <code className="break-words">{value}</code>
    </p>
  );
}

/** The approaches the question accepts, each with its complexity, and which one the code follows
 * (Q13). */
export function CodingApproaches({ question }: { question: CodingQuestion }) {
  const t = useTranslations("evaluation.coding.approaches");
  const accepted = question.accepted_approaches ?? [];
  const used = question.approach;
  if (accepted.length === 0 && !used?.used) return null;
  return (
    <div className="grid gap-2">
      <h4 className="font-medium">{t("title")}</h4>
      {used?.used ? (
        <p>
          {t("used", { approach: used.used })}{" "}
          {used.match
            ? t("matches", { name: used.match })
            : accepted.length === 0
              ? null
              : used.valid
                ? t("other")
                : t("notValid")}{" "}
          {used.note}
        </p>
      ) : null}
      {accepted.length > 0 ? (
        <ul className="grid gap-2">
          {accepted.map((one) => (
            <li key={one.name} className="grid gap-0.5">
              <p className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{one.name}</span>
                <span className="text-muted-foreground text-xs">
                  {t("complexity", { time: one.time, space: one.space })}
                </span>
                {one.name === used?.match ? <Badge>{t("this")}</Badge> : null}
              </p>
              <p className="text-muted-foreground">{one.how}</p>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
