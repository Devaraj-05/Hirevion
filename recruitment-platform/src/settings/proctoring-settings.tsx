"use client";

import {
  Badge,
  Button,
  Dialog,
  DialogContent,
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
import { useId, useState } from "react";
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
} from "@/admin/proctoring/api";
import { RuleForm } from "@/admin/proctoring/rule-form";
import { QueryFailed } from "@/data/query-failed";
import { NumberField, SwitchField } from "./fields";
import { IdentitySettings } from "./identity-settings";
import {
  nudgeProblems,
  nudgesOf,
  overridesOf,
  type Row,
  rowProblem,
  rowsOf,
  SEVERITIES,
  validSeconds,
} from "./proctoring-model";
import { SaveBar } from "./save-bar";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";

/** Settings > Proctoring (D5-2 SP-22; PRD §61, §64): what each level checks, how much each event
 * weighs, when the candidate is told, the adjustments they may ask for, and the organisation's
 * app rules. */
export function ProctoringSettings() {
  const t = useTranslations("admin.proctoring");
  const policy = useQuery({ queryKey: proctoringKeys.policy, queryFn: getPolicy });
  return (
    <SettingsPage intro={t("intro")} query={policy}>
      {(view) => (
        <>
          <Policy view={view} />
          <IdentitySettings />
          <Rules view={view} />
          <Levels view={view} />
        </>
      )}
    </SettingsPage>
  );
}

function Levels({ view }: { view: PolicyView }) {
  const t = useTranslations("admin.proctoring");
  return (
    <SettingsSection title={t("presetsTitle")} hint={t("presetsLead")}>
      <dl className="grid gap-3 text-sm sm:grid-cols-[max-content_1fr] sm:gap-x-6">
        {Object.entries(view.defaults.presets).map(([level, checks]) => (
          <div key={level} className="contents">
            <dt className="font-medium">{t(`levels.${level as "off"}`)}</dt>
            <dd className="text-muted-foreground">
              {checks.length === 0
                ? t("noChecks")
                : checks.map((check) => t(`checks.${check as "face"}`)).join(", ")}
            </dd>
          </div>
        ))}
      </dl>
    </SettingsSection>
  );
}

function Policy({ view }: { view: PolicyView }) {
  const t = useTranslations("admin.proctoring");
  const events = useTranslations("interviews.proctoring.events");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [saved, setSaved] = useState(view);
  const [rows, setRows] = useState(() => rowsOf(view));
  const [nudges, setNudges] = useState(() => nudgesOf(view));
  const [offered, setOffered] = useState<string[]>(view.accommodations_offered);
  const [tried, setTried] = useState(false);

  const kinds = view.defaults.accommodations;
  const body = {
    overrides: overridesOf(saved, rows, nudges),
    accommodations_offered: kinds.filter((kind) => offered.includes(kind)),
  };
  const before = {
    overrides: overridesOf(saved, rowsOf(saved), nudgesOf(saved)),
    accommodations_offered: kinds.filter((kind) => saved.accommodations_offered.includes(kind)),
  };
  const changed = JSON.stringify(body) !== JSON.stringify(before);
  const wrongNudges = nudgeProblems(nudges);
  const wrongRows = Object.entries(rows)
    .map(([event, row]) => [event, rowProblem(row)] as const)
    .filter(([, problem]) => problem !== null);
  const wrong = wrongRows.length > 0 || wrongNudges.cooldown || wrongNudges.most;
  const save = useMutation({
    mutationFn: () => savePolicy(body),
    onSuccess: (next) => {
      const view = { ...saved, ...next };
      queryClient.setQueryData(proctoringKeys.policy, view);
      setSaved(view);
      setRows(rowsOf(view));
      setNudges(nudgesOf(view));
      setOffered(view.accommodations_offered);
      setTried(false);
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });
  const label = (event: string) =>
    events.has(event as "FACE_ABSENT") ? events(event as "FACE_ABSENT") : event;
  const setRow = (event: string, row: Row) => setRows((now) => ({ ...now, [event]: row }));

  return (
    <form
      method="post"
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (changed && !wrong) save.mutate();
      }}
    >
      <SettingsSection title={t("weightsTitle")} hint={t("weightsLead")}>
        <TableScroll label={t("weightsTitle")} className="max-h-[28rem]">
          <table className="w-full text-sm">
            <caption className="sr-only">{t("weightsTitle")}</caption>
            <thead className="sticky top-0 z-10 bg-surface">
              <tr className="text-left text-muted-foreground text-xs">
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
                <tr key={event} className="border-separator border-t">
                  <th scope="row" className="py-1.5 pr-3 text-left font-normal">
                    {label(event)}
                  </th>
                  {row.mode === "fixed" ? (
                    <td colSpan={2} className="py-1.5">
                      <NativeSelect
                        aria-label={t("alwaysOf", { event: label(event) })}
                        value={row.severity}
                        onChange={(e) => setRow(event, { mode: "fixed", severity: e.target.value })}
                        options={SEVERITIES.map((s) => ({ value: s, label: t(`always.${s}`) }))}
                        className="max-w-52"
                      />
                    </td>
                  ) : (
                    (["warn", "critical"] as const).map((level) => (
                      <td key={level} className="py-1.5 pr-3">
                        <Input
                          // Text, not number: a number box reports what isn't a number as empty,
                          // which would read as "never" (review).
                          type="text"
                          inputMode="decimal"
                          aria-label={t(level === "warn" ? "warnOf" : "criticalOf", {
                            event: label(event),
                          })}
                          placeholder={t("never")}
                          value={row[level]}
                          aria-invalid={
                            !validSeconds(row[level]) || rowProblem(row) === "order" || undefined
                          }
                          onChange={(e) => setRow(event, { ...row, [level]: e.target.value })}
                          className="w-24"
                        />
                      </td>
                    ))
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
        {wrongRows.length > 0 ? (
          <p role="alert" className="text-danger text-sm">
            {wrongRows
              .map(([event, problem]) =>
                t(problem === "order" ? "orderOf" : "secondsOf", { event: label(event) }),
              )
              .join(" ")}
          </p>
        ) : null}
      </SettingsSection>

      <SettingsSection title={t("nudges.title")} hint={t("nudges.lead")}>
        <SwitchField
          label={t("nudges.enabled")}
          checked={nudges.enabled}
          onChange={(enabled) => setNudges((now) => ({ ...now, enabled }))}
        />
        {nudges.enabled ? (
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="grid content-start gap-1.5">
              <Label htmlFor={`${id}-from`}>{t("nudges.from")}</Label>
              <NativeSelect
                id={`${id}-from`}
                value={nudges.min_severity}
                onChange={(event) =>
                  setNudges((now) => ({
                    ...now,
                    min_severity: event.target.value as typeof now.min_severity,
                  }))
                }
                options={(["WARNING", "CRITICAL"] as const).map((value) => ({
                  value,
                  label: t(`nudges.severity.${value}`),
                }))}
              />
            </div>
            <NumberField
              label={t("nudges.cooldown")}
              min={10}
              max={3600}
              value={nudges.cooldown}
              error={wrongNudges.cooldown ? t("nudges.cooldownRange") : undefined}
              onChange={(cooldown) => setNudges((now) => ({ ...now, cooldown }))}
            />
            <NumberField
              label={t("nudges.most")}
              min={0}
              max={50}
              value={nudges.most}
              error={wrongNudges.most ? t("nudges.mostRange") : undefined}
              onChange={(most) => setNudges((now) => ({ ...now, most }))}
            />
          </div>
        ) : null}
      </SettingsSection>

      <SettingsSection title={t("accommodationsTitle")} hint={t("accommodationsLead")}>
        <div className="grid gap-3 sm:grid-cols-2">
          {kinds.map((kind) => (
            <SwitchField
              key={kind}
              label={t(`accommodations.${kind as "breaks"}`)}
              checked={offered.includes(kind)}
              onChange={(on) =>
                setOffered((now) => (on ? [...now, kind] : now.filter((one) => one !== kind)))
              }
            />
          ))}
        </div>
      </SettingsSection>
      <SaveBar changed={changed} pending={save.isPending} problem={tried && wrong} />
    </form>
  );
}

function Rules({ view }: { view: PolicyView }) {
  const t = useTranslations("admin.proctoring.rules");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const rules = useQuery({ queryKey: proctoringKeys.rules, queryFn: listRules });
  const [removing, setRemoving] = useState<AppRule | null>(null);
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
    onSuccess: () => {
      setRemoving(null);
      toast.success(t("removed"), {});
      refresh();
    },
    onError: problems.show,
  });
  const category = (key: string | null | undefined) =>
    view.categories.find((c) => c.key === key)?.name ?? key ?? "";
  const nameOf = (rule: AppRule) => rule.label || rule.value;
  const own = rules.data?.filter((rule) => !rule.platform) ?? [];
  const inherited = rules.data?.filter((rule) => rule.platform) ?? [];
  const line = (rule: AppRule) => (
    <div className="grid min-w-0 gap-0.5">
      <span className="flex flex-wrap items-center gap-2 font-medium">
        {nameOf(rule)}
        <Badge tone={rule.action === "block" ? "danger" : "success"}>
          {t(rule.action as "block")}
        </Badge>
      </span>
      <span className="break-all text-muted-foreground text-xs">
        {[
          t("matchValue", { match: t(`matches.${rule.match as "name"}`), value: rule.value }),
          ...rule.conditions.map((c) =>
            t("matchValue", {
              match: t(`matches.${c.match as "name"}`),
              value: c.value ?? "",
            }),
          ),
          ...(rule.action === "block" ? [category(rule.category)] : []),
        ].join(" · ")}
      </span>
    </div>
  );
  return (
    <SettingsSection title={t("title")} hint={t("lead")}>
      {rules.isError ? (
        <QueryFailed onRetry={() => void rules.refetch()} />
      ) : !rules.data ? (
        <Skeleton className="h-24 w-full" />
      ) : (
        <>
          {own.length === 0 ? (
            <p className="text-sm">{t("empty")}</p>
          ) : (
            <ul className="divide-y divide-separator text-sm">
              {own.map((rule) => (
                <li key={rule.id} className="flex flex-wrap items-center gap-3 py-2.5">
                  <div className="min-w-0 flex-1">{line(rule)}</div>
                  <Switch
                    checked={rule.enabled}
                    aria-label={t("enabledOf", { rule: nameOf(rule) })}
                    onCheckedChange={() => toggle.mutate(rule)}
                  />
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={t("removeOf", { rule: nameOf(rule) })}
                    onClick={() => setRemoving(rule)}
                  >
                    {t("remove")}
                  </Button>
                </li>
              ))}
            </ul>
          )}
          {inherited.length > 0 ? (
            <details className="text-sm">
              <summary className="cursor-pointer text-accent">
                {t("inherited", { count: inherited.length })}
              </summary>
              <ul className="mt-2 divide-y divide-separator">
                {inherited.map((rule) => (
                  <li key={rule.id} className="py-2.5">
                    {line(rule)}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </>
      )}
      <div className="grid gap-3 border-separator border-t pt-4">
        <h3 className="font-semibold text-sm">{t("addTitle")}</h3>
        <RuleForm
          categories={view.categories}
          pending={create.isPending}
          onSubmit={(body) => create.mutateAsync(body)}
        />
      </div>
      {removing ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setRemoving(null))}>
          <DialogContent
            title={t("removeTitle", { rule: nameOf(removing) })}
            description={t(removing.action === "block" ? "removeBlock" : "removeAllow")}
            closeLabel={t("keep")}
          >
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setRemoving(null)}>
                {t("keep")}
              </Button>
              <Button
                variant="danger"
                disabled={remove.isPending}
                onClick={() => remove.mutate(removing)}
              >
                {t("remove")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </SettingsSection>
  );
}
