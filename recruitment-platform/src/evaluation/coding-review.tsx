"use client";

import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Skeleton,
  TableScroll,
} from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { type EvaluationBody, evaluationKeys, getEvaluation } from "@/interviews/evaluation-api";
import { useFlagName } from "@/interviews/flag-names";
import type { CodingLanguage } from "@/questions/api";
import {
  CodingApproaches,
  CodingTests,
  CodingVerdicts,
  type CodingQuestion as Question,
} from "./coding-verdict";

type Coding = EvaluationBody["coding"];

/** The parts of a coding answer's mark, in the order they're read (Q16). */
const CRITERIA = [
  "correctness",
  "approach",
  "edge_cases",
  "time_complexity",
  "space_complexity",
  "code_quality",
  "readability",
] as const;

/**
 * The coding answer: the verdict with its reason first (Q14), then the total out of 100, how the
 * code did on the question's tests (Q79), its approach beside the accepted ones (Q13), and the
 * points each part earned with why and the line that shows it (Q16). It says whether the code was
 * run or only read.
 */
export function CodingReview({ id }: { id: string }) {
  const t = useTranslations("evaluation.coding");
  const evaluation = useQuery({
    queryKey: evaluationKeys.detail(id),
    queryFn: () => getEvaluation(id),
  });
  if (evaluation.isPending) return <Skeleton className="h-48 w-full" />;
  const body = evaluation.data?.evaluation;
  const coding = body?.coding;
  const questions = coding?.questions ?? [];
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-6">
        {!coding || coding.status === "pending" || questions.length === 0 ? (
          <p className="text-muted-foreground text-sm">
            {evaluation.isError
              ? t("loadFailed")
              : coding?.status === "not_asked"
                ? t("notAsked")
                : t("pending")}
          </p>
        ) : (
          <>
            <CodingVerdicts questions={questions} />
            <Total coding={coding} weight={body?.overall_parts ?? null} />
            {questions.map((question, index) => (
              <QuestionReview
                key={question.question_id}
                question={question}
                number={questions.length > 1 ? index + 1 : null}
              />
            ))}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function usePoints() {
  const format = useFormatter();
  return (value: number) => format.number(value, { maximumFractionDigits: 1 });
}

function Total({ coding, weight }: { coding: Coding; weight: EvaluationBody["overall_parts"] }) {
  const t = useTranslations("evaluation.coding");
  const points = usePoints();
  if (coding.points === null || coding.points === undefined) return null;
  return (
    <div className="grid gap-1">
      <p className="flex items-baseline gap-2">
        <span className="font-semibold text-3xl tabular-nums tracking-tight">
          {points(coding.points)}
        </span>
        <span className="text-muted-foreground text-sm">{t("outOf")}</span>
      </p>
      <p className="text-muted-foreground text-sm">
        {weight?.coding_counted ? t("counts", { weight: weight.coding_weight }) : t("apart")}{" "}
        {t(`how.${howJudged(coding)}`)}
      </p>
    </div>
  );
}

/** Whether the scored code was run on tests, only read, or some of each. */
function howJudged(coding: Coding): "run" | "mixed" | "read" {
  const scored = (coding.questions ?? []).filter((question) => question.status === "scored");
  const ran = scored.filter((question) => question.tests && question.tests.status !== "not_run");
  if (ran.length === 0) return "read";
  return ran.length === scored.length ? "run" : "mixed";
}

function QuestionReview({ question, number }: { question: Question; number: number | null }) {
  const t = useTranslations("evaluation.coding");
  const languages = useTranslations("questions.languages");
  const flagName = useFlagName();
  const points = usePoints();
  const language = question.language as CodingLanguage | null;
  const heading = [
    number === null ? null : t("question", { number }),
    question.skill,
    language ? (languages.has(language) ? languages(language) : language) : null,
  ].filter(Boolean);
  return (
    <section className="grid gap-4 border-separator border-t pt-5 text-sm first:border-t-0 first:pt-0">
      <div className="grid gap-1">
        <h3 className="font-medium">{heading.join(" · ")}</h3>
        {question.requires ? (
          <p className="text-muted-foreground">{t("requires", { text: question.requires })}</p>
        ) : null}
      </div>
      {question.status === "no_code" ? <p>{t("noCode")}</p> : null}
      {question.status === "interrupted" ? <p>{t("interrupted")}</p> : null}
      <CodingTests question={question} />
      <CodingApproaches question={question} />
      {question.status === "scored" ? (
        <TableScroll label={t("caption")}>
          <table className="w-full text-left">
            <caption className="sr-only">{t("caption")}</caption>
            <thead>
              <tr className="border-separator border-b text-muted-foreground text-xs">
                <th scope="col" className="h-9 pr-4 font-medium">
                  {t("part")}
                </th>
                <th scope="col" className="h-9 px-4 text-right font-medium">
                  {t("points")}
                </th>
                <th scope="col" className="h-9 pl-4 font-medium">
                  {t("why")}
                </th>
              </tr>
            </thead>
            <tbody>
              {CRITERIA.map((key) => {
                const criterion = question.criteria[key];
                if (!criterion) return null;
                const first = criterion.evidence[0];
                return (
                  <tr key={key} className="border-separator border-b align-top">
                    <th scope="row" className="py-2.5 pr-4 font-normal">
                      {t(`criteria.${key}`)}
                      {criterion.estimate ? (
                        <span className="block text-muted-foreground text-xs">
                          {t("estimate", { estimate: criterion.estimate })}
                        </span>
                      ) : null}
                    </th>
                    <td className="whitespace-nowrap px-4 py-2.5 text-right tabular-nums">
                      {criterion.points === null || criterion.points === undefined
                        ? t("ofTen", { score: points(criterion.score) })
                        : t("of", {
                            points: points(criterion.points),
                            max: points(criterion.max_points ?? 0),
                          })}
                    </td>
                    <td className="py-2.5 pl-4">
                      <p>{criterion.rationale}</p>
                      {first ? (
                        <p className="mt-0.5 text-muted-foreground text-xs">
                          {`${lines(t, first)} `}
                          <code className="break-words">{first.quote}</code>
                        </p>
                      ) : null}
                      {criterion.supported ? null : (
                        <p className="mt-0.5 text-muted-foreground text-xs">{t("noLine")}</p>
                      )}
                    </td>
                  </tr>
                );
              })}
              {question.points === null || question.points === undefined ? null : (
                <tr>
                  <th scope="row" className="py-2.5 pr-4 font-medium">
                    {t("total")}
                  </th>
                  <td className="whitespace-nowrap px-4 py-2.5 text-right font-medium tabular-nums">
                    {t("of", { points: points(question.points), max: 100 })}
                  </td>
                  <td />
                </tr>
              )}
            </tbody>
          </table>
        </TableScroll>
      ) : null}
      {question.summary ? <p>{question.summary}</p> : null}
      {question.defects?.length ? (
        <div className="grid gap-1.5">
          <h4 className="font-medium">{t("mistakes")}</h4>
          <ul className="grid gap-2">
            {question.defects.map((defect) => (
              <li key={`${defect.line}-${defect.problem}`} className="grid gap-0.5">
                <p>
                  {defect.problem}{" "}
                  <Badge tone={defect.breaks === "ordinary" ? "danger" : "warning"}>
                    {t(`breaks.${defect.breaks}`)}
                  </Badge>
                </p>
                <p className="text-muted-foreground text-xs">
                  {`${lines(t, defect)} `}
                  <code className="break-words">{defect.quote}</code>
                </p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {question.edge_cases_missed.length > 0 ? (
        <div className="grid gap-1.5">
          <h4 className="font-medium">{t("missed")}</h4>
          <ul className="list-disc pl-5">
            {question.edge_cases_missed.map((one) => (
              <li key={one}>{one}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {question.traces?.length ? (
        <details>
          <summary className="inline-flex min-h-6 w-fit cursor-pointer items-center text-accent hover:underline">
            {t("traces", { count: question.traces.length })}
          </summary>
          <ul className="grid gap-3 pt-2">
            {question.traces.map((trace) => (
              <li key={trace.input} className="grid gap-0.5">
                <p className="flex flex-wrap items-center gap-2">
                  <code className="break-words">{trace.input}</code>
                  <Badge tone={trace.correct ? "success" : "warning"}>
                    {trace.correct ? t("right") : t("wrong")}
                  </Badge>
                </p>
                <p className="text-muted-foreground">{trace.steps}</p>
                <p className="text-muted-foreground text-xs">
                  {t("gives", { expected: trace.expected, actual: trace.actual })}
                </p>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {question.flags.length > 0 ? (
        <p className="text-muted-foreground text-xs">
          {t("flags", { flags: question.flags.map(flagName).join("; ") })}
        </p>
      ) : null}
    </section>
  );
}

function lines(
  t: ReturnType<typeof useTranslations<"evaluation.coding">>,
  at: { line: number; end_line: number },
): string {
  return at.end_line > at.line
    ? t("lines", { from: at.line, to: at.end_line })
    : t("line", { line: at.line });
}
