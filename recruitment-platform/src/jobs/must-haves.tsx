"use client";

import { TriangleAlert } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import type { MustHaves } from "./api";

/** Of every hundred suitable people, how many meet one gate in the example. */
const MEET_ONE = 0.85;
const SHOWN = 5;

/** Whether the gates deserve a warning before the job is opened. */
export function needsAttention(found: MustHaves | undefined): found is MustHaves {
  return (found?.warnings.length ?? 0) > 0;
}

/**
 * What the job's gates do to the people who apply (audit Q32, ADR-0133): a warning, with its
 * reason, when there are more than the limit or when they turn nearly everybody away; otherwise
 * a line with how many they turn away. `count` is the number being edited, before it's saved.
 */
export function MustHavesNotice({ found, count }: { found: MustHaves; count?: number }) {
  const t = useTranslations("jobs.criteria.mustHaves");
  const format = useFormatter();
  const gates = count ?? found.items.length;
  const tooMany = gates > found.limit;
  const most = found.warnings.includes("turns_most_away");
  const checked = found.checked ?? 0;
  const away = found.turned_away ?? 0;
  const alone = [...found.items]
    .filter((item) => (item.alone ?? 0) > 0)
    .sort((a, b) => (b.alone ?? 0) - (a.alone ?? 0))
    .slice(0, SHOWN);
  if (gates === 0 || (!tooMany && checked === 0)) return null;
  const people =
    checked > 0 ? (
      <p>{t("away", { away: format.number(away), checked: format.number(checked) })}</p>
    ) : null;
  const names =
    checked > 0 && alone.length > 0 ? (
      <>
        <p>{t("alone")}</p>
        <ul className="list-disc pl-5">
          {alone.map((item) => (
            <li key={item.key}>{t("aloneItem", { name: item.label, count: item.alone ?? 0 })}</li>
          ))}
        </ul>
      </>
    ) : null;
  if (!tooMany && !most) {
    return <div className="grid gap-1 text-muted-foreground text-sm">{people}</div>;
  }
  return (
    <div role="note" className="flex gap-3 rounded-lg bg-warning-subtle p-3 text-sm">
      <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
      <div className="grid gap-1.5">
        <p className="font-medium">
          {tooMany
            ? t("tooMany", { count: gates })
            : t("most", { share: format.number(away / checked, { style: "percent" }) })}
        </p>
        <p>
          {tooMany
            ? t("tooManyWhy", {
                count: gates,
                left: Math.round(100 * MEET_ONE ** gates),
                limit: found.limit,
              })
            : t("mostWhy")}
        </p>
        {people}
        {names}
      </div>
    </div>
  );
}
