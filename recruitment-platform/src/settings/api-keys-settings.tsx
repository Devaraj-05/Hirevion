"use client";

import {
  Badge,
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  EmptyState,
  Input,
  Label,
  Skeleton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import {
  type ApiKeyView,
  apiKeyKeys,
  createKey,
  listKeys,
  revokeKey,
  SCOPES,
  type Scope,
} from "@/admin/api-keys/api";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import { dayStart } from "@/dashboard/dashboard-figures";
import { QueryFailed } from "@/data/query-failed";
import { ShownOnce } from "./shown-once";

const scopeKey = (scope: string) => scope.replace(":", "_") as "jobs_read";

/** Settings > API keys (D6-1 SP-20; ADR-0063): keys for the organisation's own systems to call
 * the public API, each with what it may read; shown once when made, revocable at any time. */
export function ApiKeysSettings() {
  const t = useTranslations("admin.apiKeys");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const keys = useQuery({ queryKey: apiKeyKeys.all, queryFn: listKeys });
  const [creating, setCreating] = useState(false);
  const [shown, setShown] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<ApiKeyView | null>(null);
  const revoke = useMutation({
    mutationFn: (id: string) => revokeKey(id),
    onSuccess: () => {
      toast.success(t("revoked"), {});
      setRevoking(null);
      void queryClient.invalidateQueries({ queryKey: apiKeyKeys.all });
    },
    onError: problems.show,
  });
  const day = (value: string | null | undefined) =>
    value ? format.dateTime(new Date(value), { dateStyle: "medium" }) : t("never");
  const expired = (key: ApiKeyView) =>
    Boolean(key.expires_at) && Date.parse(key.expires_at ?? "") <= Date.now();

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-xl text-muted-foreground text-sm">{t("lead")}</p>
        <Button onClick={() => setCreating(true)}>{t("new")}</Button>
      </div>
      {keys.isError ? (
        <QueryFailed onRetry={() => void keys.refetch()} />
      ) : !keys.data ? (
        <Skeleton className="h-40 w-full" />
      ) : keys.data.length === 0 ? (
        <EmptyState icon={<KeyRound />} title={t("empty")} description={t("emptyHint")} />
      ) : (
        <ul className="surface-card divide-y divide-separator text-sm">
          {keys.data.map((key) => (
            <li key={key.id} className="flex flex-wrap items-start justify-between gap-3 px-5 py-4">
              <div className="grid min-w-0 gap-1">
                <span className="flex flex-wrap items-center gap-2 font-medium">
                  {key.name}
                  {key.revoked_at ? (
                    <Badge tone="neutral">{t("revokedOn", { date: day(key.revoked_at) })}</Badge>
                  ) : expired(key) ? (
                    <Badge tone="warning">{t("expiredOn", { date: day(key.expires_at) })}</Badge>
                  ) : (
                    <Badge tone="success">{t("works")}</Badge>
                  )}
                </span>
                <span className="font-mono text-muted-foreground text-xs">{`${key.prefix}…`}</span>
                <span className="text-xs">
                  {key.scopes.map((scope) => t(`scopeNames.${scopeKey(scope)}`)).join(", ")}
                </span>
                <span className="text-muted-foreground text-xs">
                  {t("dates", {
                    created: day(key.created_at),
                    used: day(key.last_used_at),
                    expires: day(key.expires_at),
                  })}
                </span>
              </div>
              {key.revoked_at ? null : (
                <Button
                  variant="secondary"
                  size="sm"
                  aria-label={t("revokeOf", { name: key.name })}
                  onClick={() => setRevoking(key)}
                >
                  {t("revokeMore")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {creating ? (
        <CreateDialog
          onClose={() => setCreating(false)}
          onCreated={(key) => {
            setShown(key);
            setCreating(false);
            void queryClient.invalidateQueries({ queryKey: apiKeyKeys.all });
          }}
        />
      ) : null}
      {shown ? (
        <ShownOnce
          title={t("copyTitle")}
          lead={t("copyLead")}
          label={t("theKey")}
          secret={shown}
          onDone={() => setShown(null)}
        />
      ) : null}
      {revoking ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setRevoking(null))}>
          <DialogContent
            title={t("revokeTitle", { name: revoking.name })}
            description={t("revokeLead")}
            closeLabel={t("cancel")}
          >
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setRevoking(null)}>
                {t("cancel")}
              </Button>
              <Button
                variant="danger"
                disabled={revoke.isPending}
                onClick={() => revoke.mutate(revoking.id)}
              >
                {t("revoke")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}

function CreateDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (key: string) => void;
}) {
  const t = useTranslations("admin.apiKeys");
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const id = useId();
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<Scope[]>([]);
  const [expires, setExpires] = useState("");
  const [tried, setTried] = useState(false);
  const expiresAt = expires ? (dayStart(expires, 1) ?? null) : null;
  const wrong = {
    name: name.trim() === "",
    scopes: scopes.length === 0,
    expires: expiresAt !== null && Date.parse(expiresAt) <= Date.now(),
  };
  const create = useMutation({
    mutationFn: () =>
      withStepUp(() => createKey({ name: name.trim(), scopes, expires_at: expiresAt })),
    onSuccess: (created) => onCreated(created.key),
    onError: problems.show,
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    if (!wrong.name && !wrong.scopes && !wrong.expires) create.mutate();
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent title={t("newTitle")} description={t("newLead")} closeLabel={t("cancel")}>
        <form method="post" noValidate className="grid gap-4" onSubmit={submit}>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-name`}>{t("name")}</Label>
            <Input
              id={`${id}-name`}
              value={name}
              maxLength={80}
              aria-invalid={(tried && wrong.name) || undefined}
              aria-describedby={tried && wrong.name ? `${id}-name-problem` : undefined}
              onChange={(event) => setName(event.target.value)}
            />
            {tried && wrong.name ? (
              <p id={`${id}-name-problem`} className="text-danger text-xs">
                {t("nameNeeded")}
              </p>
            ) : null}
          </div>
          <fieldset
            className="grid gap-2"
            aria-describedby={tried && wrong.scopes ? `${id}-scopes-problem` : undefined}
          >
            <legend className="mb-2 font-medium text-sm">{t("scopes")}</legend>
            {SCOPES.map((scope) => (
              <label
                key={scope}
                htmlFor={`${id}-${scope}`}
                className="flex items-start gap-2.5 text-sm"
              >
                <Checkbox
                  id={`${id}-${scope}`}
                  className="mt-0.5"
                  checked={scopes.includes(scope)}
                  onCheckedChange={(checked) =>
                    setScopes((now) =>
                      checked === true ? [...now, scope] : now.filter((one) => one !== scope),
                    )
                  }
                />
                <span className="grid">
                  {t(`scopeNames.${scopeKey(scope)}`)}
                  <span className="text-muted-foreground text-xs">
                    {t(`scopeHints.${scopeKey(scope)}`)}
                  </span>
                </span>
              </label>
            ))}
            {tried && wrong.scopes ? (
              <p id={`${id}-scopes-problem`} className="text-danger text-xs">
                {t("scopesNeeded")}
              </p>
            ) : null}
          </fieldset>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-expires`}>{t("expires")}</Label>
            <Input
              id={`${id}-expires`}
              type="date"
              value={expires}
              aria-invalid={wrong.expires || undefined}
              aria-describedby={`${id}-expires-note`}
              onChange={(event) => setExpires(event.target.value)}
              className="w-48"
            />
            <p
              id={`${id}-expires-note`}
              className={wrong.expires ? "text-danger text-xs" : "text-muted-foreground text-xs"}
            >
              {wrong.expires ? t("expiresPast") : t("expiresHint")}
            </p>
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={create.isPending}>
              {t("create")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
