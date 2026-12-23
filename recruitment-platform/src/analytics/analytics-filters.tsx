"use client";

import { Button, Input, Label } from "@hirevion/ui";
import { useTranslations } from "next-intl";
import { useId } from "react";
import { useUrlTableState } from "@/data/use-url-table-state";
import { JobPicker } from "@/jobs/job-picker";

const FILTERS = ["from", "to", "job"] as const;

/** Which days and which job the figures are about, kept in the page's address so a view can be
 * shared. The days are the reader's own, both included. */
export function AnalyticsFilters() {
  const t = useTranslations("dashboard.filters");
  const id = useId();
  const { filters, setFilters } = useUrlTableState(FILTERS);
  const set = (name: string, value: string) => setFilters({ ...filters, [name]: value });
  const active = FILTERS.some((name) => filters[name]);
  return (
    <search aria-label={t("title")} className="flex flex-wrap items-end gap-3">
      {(["from", "to"] as const).map((name) => (
        <div key={name} className="grid gap-1.5">
          <Label htmlFor={`${id}-${name}`}>{t(name)}</Label>
          <Input
            id={`${id}-${name}`}
            type="date"
            className="w-40"
            value={filters[name] ?? ""}
            onChange={(event) => set(name, event.target.value)}
          />
        </div>
      ))}
      <JobPicker
        jobId={filters.job || undefined}
        allJobs
        onChoose={(next) => set("job", next ?? "")}
      />
      {active ? (
        <Button variant="ghost" onClick={() => setFilters({})}>
          {t("clear")}
        </Button>
      ) : null}
    </search>
  );
}
