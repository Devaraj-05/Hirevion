"use client";

import type { components } from "@hirevion/api-client";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  Input,
  Label,
  Skeleton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { CheckboxGroup } from "@/admin/fields";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import { dayStart } from "@/dashboard/dashboard-figures";
import { apiClient } from "@/data/api";
import { QueryFailed } from "@/data/query-failed";

export type ApiKeyView = components["schemas"]["ApiKeyView"];
const SCOPES = ["jobs:read", "candidates:read", "interviews:read", "results:read"] as const;
const KEYS = ["organization", "api-keys"] as const;

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function listKeys(): Promise<ApiKeyView[]> {
  return required((await apiClient().GET("/api/v1/organization/api-keys")).data);
}

export async function createKey(body: {
  name: string;
  scopes: string[];
  expires_at: string | null;
}): Promise<{ api_key: ApiKeyView; key: string }> {
  return required((await apiClient().POST("/api/v1/organization/api-keys", { body })).data);
}

export async function revokeKey(id: string): Promise<ApiKeyView> {
  return required(
    (
      await apiClient().DELETE("/api/v1/organization/api-keys/{key_id}", {
        params: { path: { key_id: id } },
      })
    ).data,
  );
}

/** Administration → API keys (D6-1 SP-20; ADR-0063): keys for the organisation's own systems to
 * call the public API, each with scopes; shown once when created, revocable at any time. */
export function ApiKeysPanel() {
  const t = useTranslations("admin.apiKeys");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const keys = useQuery({ queryKey: KEYS, queryFn: listKeys });
  const [creating, setCreating] = useState(false);
  const [shown, setShown] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<ApiKeyView | null>(null);
  const revoke = useMutation({
    mutationFn: (id: string) => revokeKey(id),
    onSuccess: () => {
      toast.success(t("revoked"), {});
      setRevoking(null);
      void queryClient.invalidateQueries({ queryKey: KEYS });
    },
    onError: problems.show,
  });
  const when = (value: string | null | undefined) =>
    value ? format.dateTime(new Date(value), { dateStyle: "medium" }) : t("never");

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-muted-foreground text-sm">{t("lead")}</p>
        <Button onClick={() => setCreating(true)}>{t("new")}</Button>
      </div>
      {shown ? (
        <Card className="border-warning">
          <CardHeader>
            <CardTitle>{t("copyTitle")}</CardTitle>
            <p className="text-sm">{t("copyLead")}</p>
          </CardHeader>
          <CardContent className="flex flex-wrap items-center gap-2">
            <code className="break-all rounded-md bg-surface-sunken px-3 py-2 font-mono text-xs">
              {shown}
            </code>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                void navigator.clipboard?.writeText(shown);
                toast.success(t("copied"), {});
              }}
            >
              {t("copy")}
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setShown(null)}>
              {t("done")}
            </Button>
          </CardContent>
        </Card>
      ) : null}
      {keys.isError ? (
        <QueryFailed onRetry={() => void keys.refetch()} />
      ) : !keys.data ? (
        <Skeleton className="h-40 w-full" />
      ) : keys.data.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("empty")}</p>
      ) : (
        <ul className="grid max-w-4xl gap-3">
          {keys.data.map((key) => (
            <li key={key.id} className="rounded-xl border border-border/70 p-4 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-2 font-medium">
                  {key.name}
                  {!key.revoked_at && key.expires_at && Date.parse(key.expires_at) <= Date.now() ? (
                    <Badge tone="warning">{t("expiredOn", { date: when(key.expires_at) })}</Badge>
                  ) : null}
                </span>
                {key.revoked_at ? (
                  <Badge tone="neutral">{t("revokedOn", { date: when(key.revoked_at) })}</Badge>
                ) : (
                  <Button variant="ghost" size="sm" onClick={() => setRevoking(key)}>
                    {t("revoke")}
                  </Button>
                )}
              </div>
              <p className="font-mono text-muted-foreground text-xs">{`${key.prefix}…`}</p>
              <p className="mt-1 flex flex-wrap gap-1">
                {key.scopes.map((scope) => (
                  <Badge key={scope} tone="accent">
                    {scope}
                  </Badge>
                ))}
              </p>
              <p className="mt-1 text-muted-foreground text-xs">
                {t("dates", {
                  created: when(key.created_at),
                  used: when(key.last_used_at),
                  expires: when(key.expires_at),
                })}
              </p>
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
            void queryClient.invalidateQueries({ queryKey: KEYS });
          }}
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
              <Button variant="ghost" onClick={() => setRevoking(null)}>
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
  const [scopes, setScopes] = useState<string[]>([]);
  const [expires, setExpires] = useState("");
  const create = useMutation({
    mutationFn: () =>
      withStepUp(() =>
        createKey({
          name: name.trim(),
          scopes,
          expires_at: expires ? (dayStart(expires, 1) ?? null) : null,
        }),
      ),
    onSuccess: (created) => onCreated(created.key),
    onError: problems.show,
  });
  const valid = name.trim().length > 0 && name.trim().length <= 80 && scopes.length > 0;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (valid) create.mutate();
  }

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent title={t("newTitle")} description={t("newLead")} closeLabel={t("cancel")}>
        <form className="grid gap-4" onSubmit={submit}>
          <div className="grid gap-1">
            <Label htmlFor={`${id}-name`}>{t("name")}</Label>
            <Input
              id={`${id}-name`}
              value={name}
              maxLength={80}
              onChange={(event) => setName(event.target.value)}
            />
          </div>
          <CheckboxGroup
            legend={t("scopes")}
            options={SCOPES.map((scope) => ({
              value: scope,
              label: scope,
              hint: t(`scopeHints.${scope.replace(":", "_") as "jobs_read"}`),
            }))}
            value={scopes}
            onChange={setScopes}
          />
          <div className="grid gap-1">
            <Label htmlFor={`${id}-expires`}>{t("expires")}</Label>
            <Input
              id={`${id}-expires`}
              type="date"
              value={expires}
              onChange={(event) => setExpires(event.target.value)}
              className="w-48"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={!valid || create.isPending}>
              {t("create")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
