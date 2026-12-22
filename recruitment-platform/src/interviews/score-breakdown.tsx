"use client";

import { useFormatter, useTranslations } from "next-intl";
import type { EvaluationBody } from "./evaluation-api";
import { formatScore } from "./evaluation-model";

/**
 * What the overall score is made of (C9; Q16, Q70, Q77): the spoken answers and the coding with
 * the share each has, and how much of the job the interview covered. When too much is missing
 * it says so and why; the number the rest would come to is then a small print, never the score.
 */
export function ScoreBreakdown({ evaluation }: { evaluation: EvaluationBody }) {
  const t = useTranslations("interviews.evaluation");
  const parts = evaluation.overall_parts;
  const withheld = evaluation.withheld_reason;
  return (
    <div className="grid gap-4">
      {withheld ? (
        <Withheld evaluation={evaluation} reason={withheld} />
      ) : (
        <p>
          <span className="text-muted-foreground text-sm">{t("overall")}</span>{" "}
          <span className="font-semibold text-2xl tabular-nums">
            {formatScore(evaluation.overall_score)}
          </span>
        </p>
      )}
      <dl className="flex flex-wrap gap-x-10 gap-y-3 text-sm">
        <Part
          label={t("parts.answers")}
          value={
            parts
              ? parts.answers === null
                ? t("notAssessed")
                : t("parts.outOfTen", { score: formatScore(parts.answers) })
              : null
          }
          share={parts?.coding_counted ? 100 - parts.coding_weight : null}
        />
        <Coding evaluation={evaluation} />
        <Part
          label={t("communication")}
          value={
            evaluation.communication.score === null
              ? t("notAssessed")
              : t("parts.outOfTen", { score: formatScore(evaluation.communication.score) })
          }
          note={t("parts.communicationNote")}
        />
      </dl>
      <Coverage evaluation={evaluation} />
    </div>
  );
}

function Part({
  label,
  value,
  share,
  note,
}: {
  label: string;
  value: string | null;
  /** The part's share of the overall score, in percent. */
  share?: number | null;
  note?: string;
}) {
  const t = useTranslations("interviews.evaluation.parts");
  if (value === null) return null;
  const hint = share === null || share === undefined ? note : t("share", { share });
  return (
    <div className="grid gap-0.5">
      <dt className="text-muted-foreground text-xs">{label}</dt>
      <dd>
        <span className="font-medium tabular-nums">{value}</span>
        {hint ? <span className="block text-muted-foreground text-xs">{hint}</span> : null}
      </dd>
    </div>
  );
}

/** The coding total out of 100 and whether it counts. */
function Coding({ evaluation }: { evaluation: EvaluationBody }) {
  const t = useTranslations("interviews.evaluation");
  const { coding, overall_parts: parts } = evaluation;
  if (coding.status === "not_asked") return null;
  const points = coding.points ?? parts?.coding_points ?? null;
  const value =
    coding.status === "interrupted"
      ? t("parts.codingInterrupted")
      : points !== null
        ? t("parts.outOfHundred", { points: Math.round(points) })
        : coding.status === "scored" && coding.score !== null
          ? t("parts.outOfTen", { score: formatScore(coding.score) })
          : t("codingPending");
  return (
    <Part
      label={t("coding")}
      value={value}
      share={parts?.coding_counted ? parts.coding_weight : null}
      {...(points !== null || coding.status === "scored" ? { note: t("parts.codingApart") } : {})}
    />
  );
}

function Withheld({
  evaluation,
  reason,
}: {
  evaluation: EvaluationBody;
  reason: NonNullable<EvaluationBody["withheld_reason"]>;
}) {
  const t = useTranslations("evaluation.withheld");
  const format = useFormatter();
  const coverage = evaluation.coverage;
  const provisional = evaluation.overall_parts?.provisional;
  const percent = (share: number) => format.number(share, { style: "percent" });
  return (
    <div className="grid gap-1 rounded-xl bg-surface-muted px-4 py-3">
      <p className="font-semibold text-lg">{t("title")}</p>
      <p className="text-sm">
        {coverage &&
        (reason !== "required_skill_not_assessed" || coverage.required_not_assessed.length > 0)
          ? t(`why.${reason}`, {
              covered: percent(coverage.skill_weight),
              minimum: percent(coverage.minimum),
              answered: coverage.answered,
              asked: coverage.asked,
              skills: format.list(coverage.required_not_assessed),
            })
          : t(`plain.${reason}`)}{" "}
        {t("decide")}
      </p>
      {provisional === null || provisional === undefined ? null : (
        <p className="text-muted-foreground text-xs">
          {t("provisional", { score: formatScore(provisional) })}
        </p>
      )}
    </div>
  );
}

/** How much of what was planned the scores rest on. */
function Coverage({ evaluation }: { evaluation: EvaluationBody }) {
  const t = useTranslations("interviews.evaluation.coverage");
  const format = useFormatter();
  const coverage = evaluation.coverage;
  if (!coverage) return null;
  const missing = coverage.not_assessed;
  return (
    <div className="grid gap-0.5 text-muted-foreground text-sm">
      <p>
        {t("line", {
          share: format.number(coverage.skill_weight, { style: "percent" }),
          answered: coverage.answered,
          asked: coverage.asked,
        })}
      </p>
      {coverage.not_answered > 0 ? (
        <p>{t("notAnswered", { count: coverage.not_answered })}</p>
      ) : null}
      {coverage.excused.length > 0 ? (
        <p>{t("excused", { count: coverage.excused.length })}</p>
      ) : null}
      {missing.length > 0 ? <p>{t("missing", { skills: format.list(missing) })}</p> : null}
    </div>
  );
}
