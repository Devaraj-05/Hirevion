"use client";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  NativeSelect,
  Skeleton,
  Switch,
  TableScroll,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import {
  type AppRule,
  createRule,
  deleteRule,
  getPolicy,
  listRules,
  type PolicyView,
  proctoringKeys,
  type RuleBody,
  savePolicy,
  setRuleEnabled,
} from "./api";
import { RuleForm } from "./rule-form";

type Overrides = Record<string, unknown> & {
  tiers?: Record<string, { warn_after_ms: number | null; critical_after_ms: number | null }>;
  fixed?: Record<string, string>;
};
type Row = { mode: "tiers"; warn: string; critical: string } | { mode: "fixed"; severity: string };

const SEVERITIES = ["INFO", "WARNING", "CRITICAL"] as const;
const seconds = (ms: number | null | undefined) =>
  ms === null || ms === undefined ? "" : String(ms / 1000);
const ms = (text: string) => (text.trim() === "" ? null : Math.round(Number(text) * 1000));
/** Empty (never) or a real, non-negative number of seconds. */
const valid = (text: string) =>
  text.trim() === "" || (Number.isFinite(Number(text)) && Number(text) >= 0);

/** Administration → Proctoring (D5-2 SP-22; PRD §61, §64): the presets, each event's weight
 * over the platform's defaults, the accommodations offered, and the organisation's app rules. */
export function ProctoringPanel() {
  const policy = useQuery({ queryKey: proctoringKeys.policy, queryFn: getPolicy });
  if (!policy.data) return <Skeleton className="h-64 w-full" />;
  return (
    <div className="grid gap-6">
      <Presets view={policy.data} />
      <Weights view={policy.data} />
      <Rules view={policy.data} />
    </div>
  );
}

function Presets({ view }: { view: PolicyView }) {
  const t = useTranslations("admin.proctoring");
  return (
    <Card className="max-w-4xl">
      <CardHeader>
        <CardTitle>{t("presetsTitle")}</CardTitle>
        <p className="text-muted-foreground text-sm">{t("presetsLead")}</p>
      </CardHeader>
      <CardContent>
        <dl className="grid gap-2 sm:grid-cols-2">
          {Object.entries(view.defaults.presets).map(([level, checks]) => (
            <div key={level} className="rounded-xl border border-border/70 p-3">
              <dt className="font-medium text-sm">{t(`levels.${level as "off"}`)}</dt>
              <dd className="mt-1 flex flex-wrap gap-1">
                {checks.length === 0 ? (
                  <span className="text-muted-foreground text-sm">{t("noChecks")}</span>
                ) : (
                  checks.map((check) => (
                    <Badge key={check} tone="neutral">
                      {t(`checks.${check as "face"}`)}
                    </Badge>
                  ))
                )}
              </dd>
            </div>
          ))}
        </dl>
      </CardContent>
    </Card>
  );
}

function rowsOf(view: PolicyView): Record<string, Row> {
  const overrides = (view.overrides ?? {}) as Overrides;
  const rows: Record<string, Row> = {};
  for (const event of view.defaults.events) {
    const fixed =
      overrides.fixed?.[event] ??
      (overrides.tiers?.[event] ? undefined : view.defaults.fixed[event]);
    const tier = overrides.tiers?.[event] ?? view.defaults.tiers[event];
    if (fixed) rows[event] = { mode: "fixed", severity: fixed };
    else if (tier)
      rows[event] = {
        mode: "tiers",
        warn: seconds(tier.warn_after_ms),
        critical: seconds(tier.critical_after_ms),
      };
  }
  return rows;
}

/** Only what differs from the platform's defaults becomes an override. */
function overridesOf(view: PolicyView, rows: Record<string, Row>): Overrides {
  const tiers: NonNullable<Overrides["tiers"]> = {};
  const fixed: Record<string, string> = {};
  for (const [event, row] of Object.entries(rows)) {
    if (row.mode === "fixed") {
      if (view.defaults.fixed[event] !== row.severity) fixed[event] = row.severity;
      continue;
    }
    const tier = { warn_after_ms: ms(row.warn), critical_after_ms: ms(row.critical) };
    const base = view.defaults.tiers[event];
    if (
      !base ||
      base.warn_after_ms !== tier.warn_after_ms ||
      base.critical_after_ms !== tier.critical_after_ms
    ) {
      tiers[event] = tier;
    }
  }
  const rest = Object.fromEntries(
    Object.entries(view.overrides ?? {}).filter(([key]) => key !== "tiers" && key !== "fixed"),
  );
  return {
    ...rest,
    ...(Object.keys(tiers).length ? { tiers } : {}),
    ...(Object.keys(fixed).length ? { fixed } : {}),
  };
}

function Weights({ view }: { view: PolicyView }) {
  const t = useTranslations("admin.proctoring");
  const events = useTranslations("interviews.proctoring.events");
  const accommodations = useTranslations("admin.proctoring.accommodations");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [rows, setRows] = useState(() => rowsOf(view));
  const [offered, setOffered] = useState(new Set(view.accommodations_offered));
  const [invalid, setInvalid] = useState(false);
  useEffect(() => {
    setRows(rowsOf(view));
    setOffered(new Set(view.accommodations_offered));
  }, [view]);
  const save = useMutation({
    mutationFn: () =>
      savePolicy({
        overrides: overridesOf(view, rows),
        accommodations_offered: view.defaults.accommodations.filter((k) => offered.has(k)),
      }),
    onSuccess: () => {
      toast.success(t("saved"), {});
      void queryClient.invalidateQueries({ queryKey: proctoringKeys.policy });
    },
    onError: problems.show,
  });
  const label = (event: string) =>
    events.has(event as "FACE_ABSENT") ? events(event as "FACE_ABSENT") : event;
  return (
    <Card className="max-w-4xl">
      <CardHeader>
        <CardTitle>{t("weightsTitle")}</CardTitle>
        <p className="text-muted-foreground text-sm">{t("weightsLead")}</p>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-5"
          onSubmit={(event) => {
            event.preventDefault();
            const bad = Object.values(rows).some(
              (row) => row.mode === "tiers" && (!valid(row.warn) || !valid(row.critical)),
            );
            setInvalid(bad);
            if (!bad) save.mutate();
          }}
        >
          <TableScroll label={t("weightsTitle")} className="max-h-[28rem]">
            <table className="w-full text-sm">
              <caption className="sr-only">{t("weightsTitle")}</caption>
              <thead className="sticky top-0 bg-surface">
                <tr className="text-left text-muted-foreground">
                  <th scope="col" className="py-2 font-medium">
                    {t("event")}
                  </th>
                  <th scope="col" className="py-2 font-medium">
                    {t("warnAfter")}
                  </th>
                  <th scope="col" className="py-2 font-medium">
                    {t("criticalAfter")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(rows).map(([event, row]) => (
                  <tr key={event} className="border-border/60 border-t">
                    <th scope="row" className="py-2 pr-3 text-left font-normal">
                      {label(event)}
                    </th>
                    {row.mode === "fixed" ? (
                      <td colSpan={2} className="py-1.5">
                        <NativeSelect
                          aria-label={t("alwaysOf", { event: label(event) })}
                          value={row.severity}
                          onChange={(e) =>
                            setRows({
                              ...rows,
                              [event]: { mode: "fixed", severity: e.target.value },
                            })
                          }
                          options={SEVERITIES.map((s) => ({ value: s, label: t(`always.${s}`) }))}
                          className="h-8 max-w-48 text-xs"
                        />
                      </td>
                    ) : (
                      (["warn", "critical"] as const).map((level) => (
                        <td key={level} className="py-1.5 pr-3">
                          <Input
                            // Text, not number: a number box reports what isn't a number as
                            // empty, which would read as "never" (review).
                            type="text"
                            inputMode="decimal"
                            aria-label={t(level === "warn" ? "warnOf" : "criticalOf", {
                              event: label(event),
                            })}
                            placeholder={t("never")}
                            value={row[level]}
                            aria-invalid={!valid(row[level])}
                            onChange={(e) =>
                              setRows({ ...rows, [event]: { ...row, [level]: e.target.value } })
                            }
                            className="h-8 w-24 text-xs"
                          />
                        </td>
                      ))
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
          <fieldset className="grid gap-2">
            <legend className="mb-1 font-medium text-sm">{t("accommodationsTitle")}</legend>
            <p className="text-muted-foreground text-xs">{t("accommodationsLead")}</p>
            <div className="grid gap-2 sm:grid-cols-2">
              {view.defaults.accommodations.map((kind) => (
                <div key={kind} className="flex items-center gap-2">
                  <Switch
                    id={`${id}-${kind}`}
                    checked={offered.has(kind)}
                    onCheckedChange={(on) => {
                      const next = new Set(offered);
                      if (on) next.add(kind);
                      else next.delete(kind);
                      setOffered(next);
                    }}
                  />
                  <Label htmlFor={`${id}-${kind}`}>{accommodations(kind as "breaks")}</Label>
                </div>
              ))}
            </div>
          </fieldset>
          {invalid ? (
            <p role="alert" className="text-danger text-sm">
              {t("invalidSeconds")}
            </p>
          ) : null}
          <div>
            <Button type="submit" disabled={save.isPending}>
              {t("save")}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function Rules({ view }: { view: PolicyView }) {
  const t = useTranslations("admin.proctoring.rules");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const rules = useQuery({ queryKey: proctoringKeys.rules, queryFn: listRules });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: proctoringKeys.rules });
  const create = useMutation({
    mutationFn: (body: RuleBody) => createRule(body),
    onSuccess: () => {
      toast.success(t("added"), {});
      refresh();
    },
    onError: problems.show,
  });
  const toggle = useMutation({
    mutationFn: (rule: AppRule) => setRuleEnabled(rule.id, !rule.enabled),
    onSuccess: refresh,
    onError: problems.show,
  });
  const remove = useMutation({
    mutationFn: (rule: AppRule) => deleteRule(rule.id),
    onSuccess: refresh,
    onError: problems.show,
  });
  const category = (key: string | null | undefined) =>
    view.categories.find((c) => c.key === key)?.name ?? key ?? "";
  return (
    <Card className="max-w-4xl">
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
        <p className="text-muted-foreground text-sm">{t("lead")}</p>
      </CardHeader>
      <CardContent className="grid gap-5">
        {!rules.data ? (
          <Skeleton className="h-24 w-full" />
        ) : (
          <ul className="grid gap-2">
            {rules.data.map((rule) => (
              <li
                key={rule.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border/70 px-3 py-2"
              >
                <div className="grid gap-0.5 text-sm">
                  <span className="flex flex-wrap items-center gap-2 font-medium">
                    <Badge tone={rule.action === "block" ? "danger" : "success"}>
                      {t(rule.action as "block")}
                    </Badge>
                    {rule.label || rule.value}
                    {rule.platform ? <Badge tone="neutral">{t("platform")}</Badge> : null}
                  </span>
                  <span className="text-muted-foreground text-xs">
                    {t("matchValue", {
                      match: t(`matches.${rule.match as "name"}`),
                      value: rule.value,
                    })}
                    {rule.conditions.map(
                      (c) => ` · ${t(`matches.${c.match as "name"}`)}: ${c.value}`,
                    )}
                    {rule.action === "block" ? ` · ${category(rule.category)}` : ""}
                  </span>
                </div>
                {rule.platform ? null : (
                  <div className="flex items-center gap-2">
                    <Switch
                      checked={rule.enabled}
                      aria-label={t("enabledOf", { rule: rule.label || rule.value })}
                      onCheckedChange={() => toggle.mutate(rule)}
                    />
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={t("removeOf", { rule: rule.label || rule.value })}
                      onClick={() => remove.mutate(rule)}
                    >
                      {t("remove")}
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        <div className="border-border/70 border-t pt-4">
          <h3 className="mb-3 font-semibold text-sm">{t("addTitle")}</h3>
          <RuleForm
            categories={view.categories}
            pending={create.isPending}
            onSubmit={(body) => create.mutateAsync(body)}
          />
        </div>
      </CardContent>
    </Card>
  );
}
