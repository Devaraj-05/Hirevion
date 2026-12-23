"use client";

import { Badge, Button, EmptyState, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cable } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useState } from "react";
import {
  type ConnectionTest,
  type IntegrationView,
  integrationKeys,
  listIntegrations,
  listRuns,
  type RunView,
  removeIntegration,
  syncIntegration,
  testIntegration,
  updateIntegration,
} from "@/admin/integrations/api";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import { QueryFailed } from "@/data/query-failed";
import { Confirm } from "./confirm";
import { IntegrationSheet } from "./integration-sheet";

/** Settings > Integrations (D6-2 SP-20; ADR-0064, ADR-0065): connections to the organisation's
 * applicant tracking system. A sync brings its jobs and candidates in and sends results back. A
 * test reads one record of each part and says in plain words what works (ADR-0129). */
export function IntegrationsSettings() {
  const t = useTranslations("admin.integrations");
  const list = useQuery({ queryKey: integrationKeys.all, queryFn: listIntegrations });
  const [connecting, setConnecting] = useState(false);
  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-xl text-muted-foreground text-sm">{t("lead")}</p>
        <Button onClick={() => setConnecting(true)}>{t("connect")}</Button>
      </div>
      {list.isError ? (
        <QueryFailed onRetry={() => void list.refetch()} />
      ) : !list.data ? (
        <Skeleton className="h-40 w-full" />
      ) : list.data.length === 0 ? (
        <EmptyState icon={<Cable />} title={t("empty")} description={t("emptyHint")} />
      ) : (
        <ul className="grid gap-4">
          {list.data.map((row) => (
            <Connection key={row.id} row={row} />
          ))}
        </ul>
      )}
      {connecting ? <IntegrationSheet onClose={() => setConnecting(false)} /> : null}
    </div>
  );
}

function Connection({ row }: { row: IntegrationView }) {
  const t = useTranslations("admin.integrations");
  const format = useFormatter();
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: integrationKeys.all });
  const sync = useMutation({
    mutationFn: () => syncIntegration(row.id),
    onSuccess: (run) => {
      if (run.status === "succeeded") toast.success(t("synced"), {});
      else toast.error(t("syncFailed"), {});
      refresh();
    },
    onError: problems.show,
  });
  const toggle = useMutation({
    mutationFn: () => withStepUp(() => updateIntegration(row.id, { enabled: !row.enabled })),
    onSuccess: refresh,
    onError: problems.show,
  });
  const remove = useMutation({
    mutationFn: () => withStepUp(() => removeIntegration(row.id)),
    onSuccess: () => {
      setRemoving(false);
      toast.success(t("removed"), {});
      // Only the list: the removed one's history can't be read again.
      void queryClient.invalidateQueries({ queryKey: integrationKeys.all, exact: true });
    },
    onError: problems.show,
  });
  // Asked for by the button, or by the form once it saved.
  const test = useQuery({
    queryKey: integrationKeys.test(row.id),
    queryFn: () => testIntegration(row.id),
    enabled: false,
    retry: false,
  });
  const base = String(row.config.base_url ?? "");
  const writesBack = ["on_behalf_of", "perform_as", "write_back", "results"].some(
    (key) => row.config[key],
  );
  return (
    <li className="surface-card grid gap-4 p-5 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="grid min-w-0 gap-1">
          <h2 className="flex flex-wrap items-center gap-2 font-semibold text-[1.0625rem]">
            {row.name}
            <Badge tone={row.enabled ? "success" : "neutral"}>
              {row.enabled ? t("on") : t("off")}
            </Badge>
          </h2>
          <p className="break-all text-muted-foreground">
            {t("at", { provider: t(`providers.${row.provider as "greenhouse"}`), address: base })}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            disabled={test.isFetching}
            aria-label={t("testOf", { name: row.name })}
            onClick={() => void test.refetch()}
          >
            {test.isFetching ? t("testing") : t("test")}
          </Button>
          <Button
            variant="secondary"
            disabled={!row.enabled || sync.isPending}
            onClick={() => sync.mutate()}
          >
            {sync.isPending ? t("syncing") : t("syncNow")}
          </Button>
        </div>
      </div>
      <div role="status">
        {test.isFetching ? (
          <p className="text-muted-foreground">{t("testRunning")}</p>
        ) : test.isError ? (
          <p className="text-danger">{t("testFailed")}</p>
        ) : test.data ? (
          <Tested result={test.data} writesBack={writesBack} />
        ) : null}
      </div>
      <p className="text-muted-foreground">
        {row.last_sync_at
          ? t("lastSync", {
              when: format.dateTime(new Date(row.last_sync_at), {
                dateStyle: "medium",
                timeStyle: "short",
              }),
            })
          : t("neverSynced")}
      </p>
      {row.last_error ? (
        <p role="alert" className="rounded-lg bg-danger-subtle p-3 text-danger">
          {t("lastError", { error: row.last_error })}
        </p>
      ) : null}
      <Runs id={row.id} />
      <div className="flex flex-wrap gap-2 border-separator border-t pt-4">
        <Button
          size="sm"
          variant="secondary"
          aria-label={t("changeOf", { name: row.name })}
          onClick={() => setEditing(true)}
        >
          {t("change")}
        </Button>
        <Button
          size="sm"
          variant="secondary"
          disabled={toggle.isPending}
          aria-label={t(row.enabled ? "switchOffOf" : "switchOnOf", { name: row.name })}
          onClick={() => toggle.mutate()}
        >
          {row.enabled ? t("switchOff") : t("switchOn")}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          aria-label={t("removeOf", { name: row.name })}
          onClick={() => setRemoving(true)}
        >
          {t("removeMore")}
        </Button>
      </div>
      {editing ? <IntegrationSheet row={row} onClose={() => setEditing(false)} /> : null}
      {removing ? (
        <Confirm
          title={t("removeTitle", { name: row.name })}
          lead={t("removeLead")}
          keep={t("cancel")}
          action={t("remove")}
          pending={remove.isPending}
          onClose={() => setRemoving(false)}
          onConfirm={() => remove.mutate()}
        />
      ) : null}
    </li>
  );
}

const FINE = ["ok", "empty", "not_set_up"];

/** What a connection test found, part by part, and what to do about it. */
function Tested({ result, writesBack }: { result: ConnectionTest; writesBack: boolean }) {
  const t = useTranslations("admin.integrations");
  return (
    <div className="grid gap-3 rounded-lg border border-separator p-4">
      <h3 className="font-medium">{result.works ? t("testWorks") : t("testTrouble")}</h3>
      <ul className="grid gap-3">
        {result.parts.map(({ part, outcome, detail }) => (
          <li key={part} className="grid gap-1">
            <span className="flex flex-wrap items-center gap-2">
              {t(`parts.${part}`)}
              <Badge
                tone={outcome === "ok" ? "success" : FINE.includes(outcome) ? "neutral" : "danger"}
              >
                {t(`outcomes.${outcome}`)}
              </Badge>
            </span>
            {outcome === "ok" ? null : (
              <span className="text-muted-foreground">
                {t(`advice.${outcome}`)}
                {part === "opt_outs" ? ` ${t("whyOptOuts")}` : null}
              </span>
            )}
            {detail ? (
              <span className="break-words text-muted-foreground text-xs">{detail}</span>
            ) : null}
          </li>
        ))}
      </ul>
      {result.works && writesBack ? (
        <p className="text-muted-foreground">{t("testNotWriting")}</p>
      ) : null}
    </div>
  );
}

/** The last twenty syncs, read when someone opens them. */
function Runs({ id }: { id: string }) {
  const t = useTranslations("admin.integrations");
  const format = useFormatter();
  const [open, setOpen] = useState(false);
  const runs = useQuery({
    queryKey: integrationKeys.runs(id),
    queryFn: () => listRuns(id),
    enabled: open,
  });
  const counts = (run: RunView) =>
    Object.entries(run.counts)
      .filter(([, value]) => value > 0)
      .map(([key, value]) =>
        t.has(`counts.${key as "jobs_created"}`)
          ? t(`counts.${key as "jobs_created"}`, { count: value })
          : t("count", { what: key.replaceAll("_", " "), value }),
      )
      .join(", ");
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-accent">{t("history")}</summary>
      <div className="mt-3">
        {runs.isError ? (
          <QueryFailed onRetry={() => void runs.refetch()} />
        ) : !runs.data ? (
          <Skeleton className="h-16 w-full" />
        ) : runs.data.length === 0 ? (
          <p>{t("noHistory")}</p>
        ) : (
          <ul className="divide-y divide-separator">
            {runs.data.map((run) => (
              <li key={run.id} className="grid gap-1 py-2.5">
                <span className="flex flex-wrap items-center gap-2">
                  {format.dateTime(new Date(run.started_at), {
                    dateStyle: "medium",
                    timeStyle: "short",
                  })}
                  <Badge tone={run.status === "succeeded" ? "success" : "danger"}>
                    {run.status === "succeeded" ? t("finished") : t("failed")}
                  </Badge>
                </span>
                <span className="text-muted-foreground">
                  {[counts(run) || (run.error ? null : t("nothingChanged")), run.error]
                    .filter(Boolean)
                    .join(". ")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </details>
  );
}
