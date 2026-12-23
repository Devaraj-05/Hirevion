"use client";

import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  EmptyState,
  Label,
  NativeSelect,
  Skeleton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Webhook } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import {
  changeWebhookSecret,
  listWebhooks,
  removeWebhook,
  testWebhook,
  updateWebhook,
  type WebhookView,
  webhookKeys,
} from "@/admin/webhooks/api";
import { QueryFailed } from "@/data/query-failed";
import { Confirm } from "./confirm";
import { ShownOnce } from "./shown-once";
import { useOutcome, WebhookLog } from "./webhook-log";
import { eventKey, WebhookSheet } from "./webhook-sheet";

/** Settings > Webhooks (Q164; ADR-0127): the organisation's own systems hear about what happens
 * here, each at its own address and with its own signing secret. */
export function WebhooksSettings() {
  const t = useTranslations("admin.webhooks");
  const list = useQuery({ queryKey: webhookKeys.all, queryFn: listWebhooks });
  const [adding, setAdding] = useState(false);
  const [secret, setSecret] = useState<string | null>(null);
  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-xl text-muted-foreground text-sm">{t("lead")}</p>
        <Button disabled={!list.data} onClick={() => setAdding(true)}>
          {t("new")}
        </Button>
      </div>
      {list.isError ? (
        <QueryFailed onRetry={() => void list.refetch()} />
      ) : !list.data ? (
        <Skeleton className="h-40 w-full" />
      ) : list.data.items.length === 0 ? (
        <EmptyState icon={<Webhook />} title={t("empty")} description={t("emptyHint")} />
      ) : (
        <ul className="grid grid-cols-[minmax(0,1fr)] gap-4">
          {list.data.items.map((row) => (
            <Address
              key={row.id}
              row={row}
              events={list.data.events}
              onSecret={(value) => setSecret(value)}
            />
          ))}
        </ul>
      )}
      {adding && list.data ? (
        <WebhookSheet
          events={list.data.events}
          onCreated={(created) => setSecret(created.secret)}
          onClose={() => setAdding(false)}
        />
      ) : null}
      {secret ? (
        <ShownOnce
          title={t("secretTitle")}
          lead={t("secretLead")}
          label={t("theSecret")}
          secret={secret}
          onDone={() => setSecret(null)}
        />
      ) : null}
    </div>
  );
}

function Address({
  row,
  events,
  onSecret,
}: {
  row: WebhookView;
  events: string[];
  onSecret: (secret: string) => void;
}) {
  const t = useTranslations("admin.webhooks");
  const format = useFormatter();
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const outcome = useOutcome();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [renewing, setRenewing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: webhookKeys.all });
  const moment = (value: string) =>
    format.dateTime(new Date(value), { dateStyle: "medium", timeStyle: "short" });
  const test = useMutation({
    mutationFn: () => testWebhook(row.id),
    onSuccess: () =>
      void queryClient.invalidateQueries({ queryKey: webhookKeys.deliveries(row.id) }),
    onError: problems.show,
  });
  const toggle = useMutation({
    mutationFn: () => withStepUp(() => updateWebhook(row.id, { enabled: !row.enabled })),
    onSuccess: refresh,
    onError: problems.show,
  });
  const remove = useMutation({
    mutationFn: () => withStepUp(() => removeWebhook(row.id)),
    onSuccess: () => {
      setRemoving(false);
      toast.success(t("removed"), {});
      refresh();
    },
    onError: problems.show,
  });
  return (
    <li className="surface-card grid grid-cols-[minmax(0,1fr)] gap-4 p-5 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="grid min-w-0 gap-1">
          <h2 className="flex flex-wrap items-center gap-2 font-semibold text-[1.0625rem]">
            {row.name}
            <Badge tone={row.enabled ? "success" : row.stopped_because ? "danger" : "neutral"}>
              {row.enabled ? t("on") : t("off")}
            </Badge>
          </h2>
          <p className="break-all text-muted-foreground">{row.url}</p>
        </div>
        <Button
          variant="secondary"
          disabled={test.isPending}
          aria-label={t("testOf", { name: row.name })}
          onClick={() => test.mutate()}
        >
          {test.isPending ? t("testing") : t("test")}
        </Button>
      </div>
      {row.stopped_because && row.stopped_at ? (
        <p role="alert" className="rounded-lg bg-danger-subtle p-3 text-danger">
          {t(`stopped.${row.stopped_because}`, { when: moment(row.stopped_at) })}
        </p>
      ) : row.enabled && row.failing_since ? (
        <p role="alert" className="rounded-lg bg-warning-subtle p-3 text-warning">
          {t("failing", { when: moment(row.failing_since) })}
        </p>
      ) : null}
      {/* Empty until a test is sent, and then it shouldn't leave a gap. */}
      <div role="status" className={test.data ? undefined : "-mt-4"}>
        {test.data ? (
          <p
            className={
              test.data.status === "delivered"
                ? "rounded-lg bg-success-subtle p-3 text-success"
                : "rounded-lg bg-danger-subtle p-3 text-danger"
            }
          >
            {`${t(test.data.status === "delivered" ? "testArrived" : "testLost")} ${outcome(test.data)}`}
          </p>
        ) : null}
      </div>
      <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[max-content_1fr]">
        <dt className="text-muted-foreground">{t("tellsAbout")}</dt>
        <dd>
          {row.events.length === events.length ? (
            t("allEvents", { count: events.length })
          ) : (
            <ul className="grid gap-x-6 gap-y-0.5 lg:grid-cols-2">
              {row.events.map((event) => (
                <li key={event}>{t(`eventNames.${eventKey(event)}`)}</li>
              ))}
            </ul>
          )}
        </dd>
        <dt className="text-muted-foreground">{t("lastArrived")}</dt>
        <dd>{row.last_success_at ? moment(row.last_success_at) : t("neverArrived")}</dd>
        {row.previous_secret_until ? (
          <>
            <dt className="text-muted-foreground">{t("oldSecret")}</dt>
            <dd>{t("oldSecretUntil", { when: moment(row.previous_secret_until) })}</dd>
          </>
        ) : null}
      </dl>
      <WebhookLog id={row.id} enabled={row.enabled} />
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
          aria-label={t("renewOf", { name: row.name })}
          onClick={() => setRenewing(true)}
        >
          {t("renewMore")}
        </Button>
        <Button
          size="sm"
          variant="secondary"
          disabled={toggle.isPending}
          aria-label={t(row.enabled ? "turnOffOf" : "turnOnOf", { name: row.name })}
          onClick={() => toggle.mutate()}
        >
          {row.enabled ? t("turnOff") : t("turnOn")}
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
      {editing ? (
        <WebhookSheet
          row={row}
          events={events}
          onCreated={() => undefined}
          onClose={() => setEditing(false)}
        />
      ) : null}
      {renewing ? (
        <NewSecret row={row} onSecret={onSecret} onClose={() => setRenewing(false)} />
      ) : null}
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

const OVERLAPS = [24, 72, 168, 0] as const;

function NewSecret({
  row,
  onSecret,
  onClose,
}: {
  row: WebhookView;
  onSecret: (secret: string) => void;
  onClose: () => void;
}) {
  const t = useTranslations("admin.webhooks");
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const id = useId();
  const [hours, setHours] = useState<number>(OVERLAPS[0]);
  const renew = useMutation({
    mutationFn: () => withStepUp(() => changeWebhookSecret(row.id, hours)),
    onSuccess: (made) => {
      void queryClient.invalidateQueries({ queryKey: webhookKeys.all });
      onSecret(made.secret);
      onClose();
    },
    onError: problems.show,
  });
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("renewTitle", { name: row.name })}
        description={t("renewLead")}
        closeLabel={t("cancel")}
      >
        <div className="grid gap-1.5">
          <Label htmlFor={id}>{t("keepOld")}</Label>
          <NativeSelect
            id={id}
            value={String(hours)}
            aria-describedby={`${id}-note`}
            options={OVERLAPS.map((one) => ({
              value: String(one),
              label: one ? t("keepDays", { count: one / 24 }) : t("keepNot"),
            }))}
            onChange={(event) => setHours(Number(event.target.value))}
          />
          <p id={`${id}-note`} className="text-muted-foreground text-xs">
            {t(hours ? "keepHint" : "keepNotHint")}
          </p>
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>
            {t("cancel")}
          </Button>
          <Button disabled={renew.isPending} onClick={() => renew.mutate()}>
            {t("renew")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
