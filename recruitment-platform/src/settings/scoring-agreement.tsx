"use client";

import { Skeleton, TableScroll } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { QueryFailed } from "@/data/query-failed";
import { DIMENSIONS } from "@/interviews/evaluation-model";
import {
  type AgreementComparison,
  type AgreementReport,
  getAgreement,
  scoringKeys,
} from "@/scoring/api";
import { Figures } from "@/ui/figures";
import { OpenAgreement } from "./open-agreement";
import { SettingsSection } from "./settings-section";

const DASH = "—";

/**
 * Settings > Scoring checks (Q73): how closely the people who scored the same interviews by
 * themselves agree with each other, and with the AI. Until enough interviews have been scored it
 * gives the counts and says how many more are needed, never a figure.
 */
export function ScoringAgreement() {
  const t = useTranslations("settings.scoring");
  const report = useQuery({ queryKey: scoringKeys.agreement, queryFn: getAgreement });
  return (
    <div className="grid gap-6">
      <p className="text-muted-foreground text-sm">{t("intro")}</p>
      {report.data ? (
        <Report report={report.data} />
      ) : report.isError ? (
        <QueryFailed onRetry={() => void report.refetch()} />
      ) : (
        <div className="grid gap-4" aria-hidden>
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      )}
      <SettingsSection title={t("open.title")} hint={t("open.hint")}>
        <OpenAgreement />
      </SettingsSection>
    </div>
  );
}

function Report({ report }: { report: AgreementReport }) {
  const t = useTranslations("settings.scoring");
  const people = report.human_human;
  const automated = report.human_ai;
  return (
    <div className="grid gap-6">
      <Figures
        label={t("counts.label")}
        items={[
          { key: "interviews", label: t("counts.interviews"), value: report.interviews },
          { key: "two", label: t("counts.two"), value: report.scored_by_two },
          { key: "reviewers", label: t("counts.reviewers"), value: report.reviewers },
          { key: "open", label: t("counts.open"), value: report.open_sheets },
        ]}
      />
      <SettingsSection title={t("result")}>
        {people.enough || automated.enough ? (
          <div className="grid gap-5">
            {report.ai_as_close_as_people === null ||
            report.ai_as_close_as_people === undefined ? null : (
              <p className="text-sm">
                {t(report.ai_as_close_as_people ? "asClose" : "notAsClose")}
              </p>
            )}
            <Comparison people={people} automated={automated} />
          </div>
        ) : null}
        {people.enough ? null : <TooFew which="people" of={people} report={report} />}
        {automated.enough ? null : <TooFew which="automated" of={automated} report={report} />}
        <p className="text-muted-foreground text-xs">
          {t("explain", { target: report.target_kappa.toFixed(1) })}
        </p>
      </SettingsSection>
    </div>
  );
}

function TooFew({
  which,
  of,
  report,
}: {
  which: "people" | "automated";
  of: AgreementComparison;
  report: AgreementReport;
}) {
  const t = useTranslations("settings.scoring");
  return (
    <p className="text-sm">
      <span className="font-medium">{t(`columns.${which}`)}</span>
      {": "}
      {t("tooFew", {
        interviews: of.interviews,
        needed: report.minimum.interviews,
        answers: of.answers,
        neededAnswers: report.minimum.answers,
      })}
    </p>
  );
}

/** The figures side by side, then the agreement on each part of an answer's score. */
function Comparison({
  people,
  automated,
}: {
  people: AgreementComparison;
  automated: AgreementComparison;
}) {
  const t = useTranslations("settings.scoring");
  const dimensions = useTranslations("interviews.evaluation.dimensions");
  const format = useFormatter();
  const two = (value: number | null | undefined, sign = false) =>
    value === null || value === undefined
      ? DASH
      : format.number(value, {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
          signDisplay: sign ? "exceptZero" : "auto",
        });
  const share = (value: number | null | undefined) =>
    value === null || value === undefined ? DASH : format.number(value, { style: "percent" });
  const kappa = (of: AgreementComparison) =>
    of.weighted_kappa === null || of.weighted_kappa === undefined
      ? DASH
      : `${two(of.weighted_kappa)} ${t(of.meets_target ? "meets" : "below")}`;
  const rows: { key: string; label: string; people: string; automated: string }[] = [
    { key: "kappa", label: t("rows.kappa"), people: kappa(people), automated: kappa(automated) },
    {
      key: "within",
      label: t("rows.withinOne"),
      people: share(people.within_one),
      automated: share(automated.within_one),
    },
    {
      key: "gap",
      label: t("rows.gap"),
      people: two(people.mean_abs_diff),
      automated: two(automated.mean_abs_diff),
    },
    {
      key: "difference",
      label: t("rows.difference"),
      people: DASH,
      automated: two(automated.mean_difference, true),
    },
    {
      key: "answers",
      label: t("rows.answers"),
      people: format.number(people.answers),
      automated: format.number(automated.answers),
    },
  ];
  const parts = DIMENSIONS.filter(
    (dimension) => people.by_dimension[dimension] || automated.by_dimension[dimension],
  ).map((dimension) => ({
    key: dimension,
    label: dimensions(dimension),
    people: two(people.by_dimension[dimension]?.weighted_kappa),
    automated: two(automated.by_dimension[dimension]?.weighted_kappa),
  }));
  return (
    <div className="grid gap-6">
      <FiguresTable caption={t("result")} first={t("measure")} rows={rows} />
      {parts.length > 0 ? (
        <div className="grid gap-2">
          <h3 className="font-medium text-sm">{t("byPart")}</h3>
          <FiguresTable caption={t("byPart")} first={t("part")} rows={parts} />
        </div>
      ) : null}
    </div>
  );
}

function FiguresTable({
  caption,
  first,
  rows,
}: {
  caption: string;
  first: string;
  rows: readonly { key: string; label: string; people: string; automated: string }[];
}) {
  const t = useTranslations("settings.scoring.columns");
  return (
    <TableScroll label={caption}>
      <table className="w-full text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-separator border-b text-left text-muted-foreground text-xs">
            <th scope="col" className="h-9 pr-4 font-medium">
              {first}
            </th>
            <th scope="col" className="h-9 px-4 text-right font-medium">
              {t("people")}
            </th>
            <th scope="col" className="h-9 pl-4 text-right font-medium">
              {t("automated")}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className="border-separator border-b last:border-b-0">
              <th scope="row" className="h-10 pr-4 text-left font-normal">
                {row.label}
              </th>
              <td className="px-4 text-right tabular-nums">{row.people}</td>
              <td className="pl-4 text-right tabular-nums">{row.automated}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}
