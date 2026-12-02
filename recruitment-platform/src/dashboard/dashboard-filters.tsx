"use client";

import { Button, Input, Label, Select, type SelectOption } from "@hirevion/ui";
import { CalendarRange, ListFilter, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId } from "react";
import { useUrlTableState } from "@/data/use-url-table-state";
import { DASHBOARD_FILTERS, type DataFilter, INTERVIEW_STATUSES, PIPELINE_STATUSES } from "./model";

const DATA_FILTERS: readonly DataFilter[] = ["job", "recruiter", "team", "department"];

interface DashboardFiltersProps {
  /** Choices for the organisation-data filters; a filter without choices is disabled. */
  options?: Partial<Record<DataFilter, SelectOption[]>>;
}

// A compact control: each names itself while empty (its label stays for screen readers).
const compact = "h-8 w-auto min-w-36 rounded-full border-border bg-surface px-3 text-[0.8rem]";

/**
 * The PRD §10 filters as one toolbar above the figures, kept in the URL so a filtered dashboard
 * can be shared or reloaded. Each control shows its name while it has no value.
 */
export function DashboardFilters({ options = {} }: DashboardFiltersProps) {
  const t = useTranslations("dashboard.filters");
  const statuses = useTranslations("dashboard.pipeline.status");
  const interviewStatuses = useTranslations("dashboard.interviewStatus");
  const base = useId();
  const { filters, setFilters } = useUrlTableState(DASHBOARD_FILTERS);
  const set = (name: string, value: string) => setFilters({ ...filters, [name]: value });
  const id = (name: string) => `${base}-${name}`;
  const active = Object.values(filters).filter((value) => value).length;

  const select = (name: string, label: string, choices: SelectOption[], disabled = false) => (
    <div key={name}>
      <Label htmlFor={id(name)} className="sr-only">
        {label}
      </Label>
      <Select
        id={id(name)}
        options={choices}
        placeholder={label}
        value={filters[name] ?? ""}
        onValueChange={(value) => set(name, value)}
        disabled={disabled}
        className={compact}
      />
    </div>
  );

  return (
    <search aria-label={t("title")} className="flex flex-wrap items-center gap-2">
      <ListFilter className="size-4 text-muted-foreground" aria-hidden />
      <div className="flex h-8 items-center gap-1.5 rounded-full border border-border bg-surface pr-1 pl-3 text-[0.8rem]">
        <CalendarRange className="size-3.5 text-muted-foreground" aria-hidden />
        {(["from", "to"] as const).map((name, index) => (
          <div key={name} className="flex items-center gap-1.5">
            {index > 0 ? (
              <span aria-hidden className="text-muted-foreground">
                {"–"}
              </span>
            ) : null}
            <Label htmlFor={id(name)} className="sr-only">
              {t(name)}
            </Label>
            <Input
              id={id(name)}
              type="date"
              value={filters[name] ?? ""}
              onChange={(event) => set(name, event.target.value)}
              className="h-7 w-[8.75rem] border-0 bg-transparent px-1 text-[0.8rem] shadow-none focus-visible:ring-1"
            />
          </div>
        ))}
      </div>
      {DATA_FILTERS.map((name) => {
        const choices = options[name] ?? [];
        return select(name, t(name), choices, choices.length === 0);
      })}
      {select(
        "candidateStatus",
        t("candidateStatus"),
        PIPELINE_STATUSES.map((status) => ({ value: status, label: statuses(status) })),
      )}
      {select(
        "interviewStatus",
        t("interviewStatus"),
        INTERVIEW_STATUSES.map((status) => ({ value: status, label: interviewStatuses(status) })),
      )}
      {active > 0 ? (
        <div className="ml-auto flex items-center gap-2">
          <span className="text-[0.8rem] text-muted-foreground tabular-nums">
            {t("active", { count: active })}
          </span>
          <Button variant="ghost" size="sm" onClick={() => setFilters({})}>
            <X className="size-3.5" aria-hidden />
            {t("clear")}
          </Button>
        </div>
      ) : null}
    </search>
  );
}
