"use client";

import { Badge } from "@hirevion/ui";
import { useTranslations } from "next-intl";
import { useId } from "react";
import type { ProctoringEvents } from "@/review/api";

type NotChecked = NonNullable<ProctoringEvents["browser"]>["not_checked"];

/**
 * An interview taken in a browser (ADR-0164): what nobody could look at because of it. It stands
 * where the app check and the list of programs would, so that neither reads as clean.
 */
export function BrowserSession({ notChecked }: { notChecked: NotChecked }) {
  const t = useTranslations("evaluation.browser");
  const heading = useId();
  return (
    <section aria-labelledby={heading}>
      <h3 id={heading} className="font-semibold text-[1.0625rem] tracking-tight">
        {t("title")}
      </h3>
      <p className="mt-1 max-w-3xl text-muted-foreground text-sm">{t("lead")}</p>
      <ul className="surface-card mt-3 grid divide-y divide-border text-sm">
        {notChecked.map((item) => (
          <li key={item} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
            <span>{t(`items.${item}`)}</span>
            <Badge tone="neutral">{t("notChecked")}</Badge>
          </li>
        ))}
      </ul>
    </section>
  );
}
