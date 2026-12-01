"use client";

import type { components } from "@hirevion/api-client";
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  Input,
  Label,
  NativeSelect,
  Skeleton,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import { apiClient } from "@/data/api";
import { QueryFailed } from "@/data/query-failed";

export type IntegrationView = components["schemas"]["IntegrationView"];
export type RunView = components["schemas"]["RunView"];
const KEYS = ["organization", "integrations"] as const;

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export const integrationsApi = {
  async list(): Promise<IntegrationView[]> {
    return required((await apiClient().GET("/api/v1/organization/integrations")).data);
  },
  async create(body: {
    provider: string;
    name: string;
    config: Record<string, unknown>;
    secrets: Record<string, string>;
  }): Promise<IntegrationView> {
    return required((await apiClient().POST("/api/v1/organization/integrations", { body })).data);
  },
  async update(id: string, body: { enabled: boolean }): Promise<IntegrationView> {
    return required(
      (
        await apiClient().PATCH("/api/v1/organization/integrations/{integration_id}", {
          params: { path: { integration_id: id } },
          body,
        })
      ).data,
    );
  },
  async remove(id: string): Promise<void> {
    await apiClient().DELETE("/api/v1/organization/integrations/{integration_id}", {
      params: { path: { integration_id: id } },
    });
  },
  async sync(id: string): Promise<RunView> {
    return required(
      (
        await apiClient().POST("/api/v1/organization/integrations/{integration_id}/sync", {
          params: { path: { integration_id: id } },
        })
      ).data,
    );
  },
};

/** The vendors with an adapter of their own (ADR-0065): their secret, and the setting that names
 * the vendor user results are written as (without it, results aren't written back). */
export interface Vendor {
  /** One API key, a user name and password, or an OAuth client with a refresh token. */
  login: "api_key" | "user_password" | "oauth_refresh";
  /** A required setting of the vendor's own (Workday's tenant, iCIMS's customer id). */
  extra?: "tenant" | "customer_id";
  /** The setting naming the vendor user results are written as, if the vendor has one. */
  writeAs?: string;
  /** Whether results are written back by a switch (`write_back`). */
  writeBack?: boolean;
  /** Whether the base URL must be given (tenant hosts). */
  baseRequired?: boolean;
}

export const VENDORS: Record<string, Vendor> = {
  greenhouse: { login: "api_key", writeAs: "on_behalf_of" },
  lever: { login: "api_key", writeAs: "perform_as" },
  successfactors: { login: "user_password", writeBack: true, baseRequired: true },
  oracle_recruiting: { login: "user_password", baseRequired: true },
  workday: { login: "oauth_refresh", baseRequired: true, extra: "tenant" },
  icims: { login: "user_password", extra: "customer_id" },
};

/** The request a vendor's form makes. */
export function vendorBody(
  provider: string,
  vendor: Vendor,
  form: {
    name: string;
    baseUrl: string;
    writeAs: string;
    writeBack: boolean;
    token: string;
    password: string;
    refresh?: string;
    extra?: string;
  },
) {
  return {
    provider,
    name: form.name.trim(),
    config: {
      ...(form.baseUrl.trim() ? { base_url: form.baseUrl.trim() } : {}),
      ...(vendor.writeAs && form.writeAs.trim() ? { [vendor.writeAs]: form.writeAs.trim() } : {}),
      ...(vendor.writeBack ? { write_back: form.writeBack } : {}),
      ...(vendor.extra ? { [vendor.extra]: (form.extra ?? "").trim() } : {}),
    },
    secrets:
      vendor.login === "api_key"
        ? { api_key: form.token }
        : vendor.login === "oauth_refresh"
          ? {
              client_id: form.token,
              client_secret: form.password,
              refresh_token: form.refresh ?? "",
            }
          : { username: form.token, password: form.password },
  };
}

/** The mapping a new custom REST integration starts from (ADR-0064); edited to fit the ATS. */
export const MAPPING_TEMPLATE = JSON.stringify(
  {
    jobs: {
      path: "/jobs",
      items: "/data",
      fields: { external_id: "/id", title: "/title", location: "/location" },
      closed_values: ["closed"],
    },
    candidates: {
      path: "/jobs/{job_id}/applications",
      items: "/data",
      fields: {
        application_external_id: "/id",
        external_id: "/candidate/id",
        name: "/candidate/name",
        email: "/candidate/email",
      },
    },
    results: {
      method: "POST",
      path: "/applications/{application_id}/results",
      fields: { score: "overall_score", status: "hiring_status" },
    },
  },
  null,
  2,
);

/** Administration → Integrations (D6-2 SP-20; ADR-0064): connections to the organisation's
 * applicant tracking system; each sync pulls jobs and candidates and pushes results. */
export function IntegrationsPanel() {
  const t = useTranslations("admin.integrations");
  const format = useFormatter();
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const list = useQuery({ queryKey: KEYS, queryFn: integrationsApi.list });
  const [connecting, setConnecting] = useState(false);
  const [removing, setRemoving] = useState<IntegrationView | null>(null);
  const [lastRun, setLastRun] = useState<Record<string, RunView>>({});
  const refresh = () => void queryClient.invalidateQueries({ queryKey: KEYS });
  const sync = useMutation({
    mutationFn: (id: string) => integrationsApi.sync(id),
    onSuccess: (run, id) => {
      setLastRun((runs) => ({ ...runs, [id]: run }));
      if (run.status === "succeeded") toast.success(t("synced"), {});
      else toast.error(t("syncFailed"), {});
      refresh();
    },
    onError: problems.show,
  });
  const toggle = useMutation({
    mutationFn: (row: IntegrationView) =>
      withStepUp(() => integrationsApi.update(row.id, { enabled: !row.enabled })),
    onSuccess: refresh,
    onError: problems.show,
  });
  const remove = useMutation({
    mutationFn: (id: string) => withStepUp(() => integrationsApi.remove(id)),
    onSuccess: () => {
      setRemoving(null);
      toast.success(t("removed"), {});
      refresh();
    },
    onError: problems.show,
  });
  const when = (value: string | null | undefined) =>
    value
      ? format.dateTime(new Date(value), { dateStyle: "medium", timeStyle: "short" })
      : t("never");
  const counts = (run: RunView) =>
    Object.entries(run.counts)
      .map(([key, value]) => t("count", { what: key.replaceAll("_", " "), value }))
      .join(", ") || t("nothingChanged");

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-muted-foreground text-sm">{t("lead")}</p>
        <Button onClick={() => setConnecting(true)}>{t("connect")}</Button>
      </div>
      {list.isError ? (
        <QueryFailed onRetry={() => void list.refetch()} />
      ) : !list.data ? (
        <Skeleton className="h-40 w-full" />
      ) : list.data.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("empty")}</p>
      ) : (
        <ul className="grid max-w-4xl gap-3">
          {list.data.map((row) => (
            <li key={row.id} className="grid gap-2 rounded-xl border border-border/70 p-4 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-2 font-medium">
                  {row.name}
                  <Badge tone="neutral">{row.provider}</Badge>
                  <Badge tone={row.enabled ? "success" : "warning"}>
                    {row.enabled ? t("on") : t("off")}
                  </Badge>
                </span>
                <span className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    disabled={!row.enabled || sync.isPending}
                    onClick={() => sync.mutate(row.id)}
                  >
                    {t("syncNow")}
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => toggle.mutate(row)}>
                    {row.enabled ? t("switchOff") : t("switchOn")}
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setRemoving(row)}>
                    {t("remove")}
                  </Button>
                </span>
              </div>
              <p className="font-mono text-muted-foreground text-xs">
                {String(row.config.base_url ?? "")}
              </p>
              <p className="text-muted-foreground text-xs">
                {t("lastSync", { when: when(row.last_sync_at) })}
              </p>
              {row.last_error ? (
                <p role="alert" className="text-danger text-xs">
                  {t("lastError", { error: row.last_error })}
                </p>
              ) : null}
              {lastRun[row.id] ? (
                <p role="status" className="text-xs">
                  {counts(lastRun[row.id] as RunView)}
                </p>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {connecting ? (
        <ConnectDialog
          onClose={() => setConnecting(false)}
          onDone={() => {
            setConnecting(false);
            refresh();
          }}
        />
      ) : null}
      {removing ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setRemoving(null))}>
          <DialogContent
            title={t("removeTitle", { name: removing.name })}
            description={t("removeLead")}
            closeLabel={t("cancel")}
          >
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setRemoving(null)}>
                {t("cancel")}
              </Button>
              <Button
                variant="danger"
                disabled={remove.isPending}
                onClick={() => remove.mutate(removing.id)}
              >
                {t("remove")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}

/** Parses the mapping; the error message names where it broke. */
export function parseMapping(text: string): Record<string, unknown> | string {
  try {
    const parsed: unknown = JSON.parse(text);
    return parsed !== null && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : "notObject";
  } catch {
    return "notJson";
  }
}

function ConnectDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const t = useTranslations("admin.integrations");
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const id = useId();
  const [provider, setProvider] = useState("custom_rest");
  const vendor = VENDORS[provider];
  const [writeAs, setWriteAs] = useState("");
  const [writeBack, setWriteBack] = useState(false);
  const [password, setPassword] = useState("");
  const [refresh, setRefresh] = useState("");
  const [extra, setExtra] = useState("");
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [scheme, setScheme] = useState("bearer");
  const [header, setHeader] = useState("");
  const [token, setToken] = useState("");
  const [mapping, setMapping] = useState(MAPPING_TEMPLATE);
  const parsed = parseMapping(mapping);
  const create = useMutation({
    mutationFn: () =>
      withStepUp(() =>
        integrationsApi.create(
          vendor
            ? vendorBody(provider, vendor, {
                name,
                baseUrl,
                writeAs,
                writeBack,
                token,
                password,
                refresh,
                extra,
              })
            : {
                provider,
                name: name.trim(),
                config: {
                  ...(typeof parsed === "string" ? {} : parsed),
                  base_url: baseUrl.trim(),
                  auth: scheme === "bearer" ? { scheme } : { scheme, header: header.trim() },
                },
                secrets: { token },
              },
        ),
      ),
    onSuccess: () => {
      toast.success(t("connected"), {});
      onDone();
    },
    onError: problems.show,
  });
  const valid =
    name.trim() !== "" &&
    token !== "" &&
    (vendor
      ? (vendor.baseRequired ? baseUrl.trim() !== "" : true) &&
        (baseUrl.trim() === "" || baseUrl.trim().startsWith("https://")) &&
        (vendor.login === "api_key" || password !== "") &&
        (vendor.login !== "oauth_refresh" || refresh !== "") &&
        (!vendor.extra || extra.trim() !== "")
      : baseUrl.trim().startsWith("https://") &&
        typeof parsed !== "string" &&
        (scheme === "bearer" || header.trim() !== ""));

  function submit(event: FormEvent) {
    event.preventDefault();
    if (valid) create.mutate();
  }

  const field = (key: string, label: string, input: React.ReactNode) => (
    <div className="grid gap-1">
      <Label htmlFor={`${id}-${key}`}>{label}</Label>
      {input}
    </div>
  );
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("connectTitle")}
        description={t("connectLead")}
        closeLabel={t("cancel")}
      >
        <form className="grid gap-3" onSubmit={submit}>
          {field(
            "provider",
            t("provider"),
            <NativeSelect
              id={`${id}-provider`}
              value={provider}
              onChange={(e) => {
                setProvider(e.target.value);
                setExtra("");
                setRefresh("");
                setWriteAs("");
              }}
              options={[
                { value: "custom_rest", label: t("providers.custom_rest") },
                { value: "greenhouse", label: t("providers.greenhouse") },
                { value: "lever", label: t("providers.lever") },
                { value: "successfactors", label: t("providers.successfactors") },
                { value: "oracle_recruiting", label: t("providers.oracle_recruiting") },
                { value: "workday", label: t("providers.workday") },
                { value: "icims", label: t("providers.icims") },
              ]}
            />,
          )}
          {field(
            "name",
            t("name"),
            <Input
              id={`${id}-name`}
              value={name}
              maxLength={80}
              onChange={(e) => setName(e.target.value)}
            />,
          )}
          {field(
            "url",
            vendor && !vendor.baseRequired ? t("baseUrlOptional") : t("baseUrl"),
            <Input
              id={`${id}-url`}
              value={baseUrl}
              placeholder="https://ats.example.com/api"
              onChange={(e) => setBaseUrl(e.target.value)}
            />,
          )}
          {vendor?.extra
            ? field(
                "extra",
                t(`extra.${vendor.extra}`),
                <Input
                  id={`${id}-extra`}
                  value={extra}
                  onChange={(e) => setExtra(e.target.value)}
                />,
              )
            : null}
          {vendor?.writeBack ? (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={writeBack}
                onChange={(e) => setWriteBack(e.target.checked)}
              />
              {t("writeBack")}
            </label>
          ) : null}
          {vendor?.writeAs
            ? field(
                "writeAs",
                t("writeAs"),
                <Input
                  id={`${id}-writeAs`}
                  value={writeAs}
                  onChange={(e) => setWriteAs(e.target.value)}
                />,
              )
            : null}
          {vendor
            ? null
            : field(
                "scheme",
                t("auth"),
                <NativeSelect
                  id={`${id}-scheme`}
                  value={scheme}
                  onChange={(e) => setScheme(e.target.value)}
                  options={[
                    { value: "bearer", label: t("bearer") },
                    { value: "header", label: t("header") },
                  ]}
                />,
              )}
          {!vendor && scheme === "header"
            ? field(
                "header",
                t("headerName"),
                <Input
                  id={`${id}-header`}
                  value={header}
                  onChange={(e) => setHeader(e.target.value)}
                />,
              )
            : null}
          {field(
            "token",
            vendor?.login === "oauth_refresh"
              ? t("clientId")
              : vendor?.login === "user_password"
                ? t(provider === "successfactors" ? "usernameSf" : "username")
                : vendor
                  ? t("apiKey")
                  : t("token"),
            <Input
              id={`${id}-token`}
              type={vendor && vendor.login !== "api_key" ? "text" : "password"}
              autoComplete="off"
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />,
          )}
          {vendor && vendor.login !== "api_key"
            ? field(
                "password",
                vendor.login === "oauth_refresh" ? t("clientSecret") : t("password"),
                <Input
                  id={`${id}-password`}
                  type="password"
                  autoComplete="off"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />,
              )
            : null}
          {vendor?.login === "oauth_refresh"
            ? field(
                "refresh",
                t("refreshToken"),
                <Input
                  id={`${id}-refresh`}
                  type="password"
                  autoComplete="off"
                  value={refresh}
                  onChange={(e) => setRefresh(e.target.value)}
                />,
              )
            : null}
          <div className="grid gap-1" hidden={Boolean(vendor)}>
            <Label htmlFor={`${id}-mapping`}>{t("mapping")}</Label>
            <Textarea
              id={`${id}-mapping`}
              rows={12}
              className="font-mono text-xs"
              value={mapping}
              aria-invalid={typeof parsed === "string" ? true : undefined}
              aria-describedby={`${id}-mapping-hint`}
              onChange={(e) => setMapping(e.target.value)}
            />
            <span
              id={`${id}-mapping-hint`}
              className={
                typeof parsed === "string" ? "text-danger text-xs" : "text-muted-foreground text-xs"
              }
            >
              {typeof parsed === "string" ? t("mappingInvalid") : t("mappingHint")}
            </span>
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={!valid || create.isPending}>
              {t("connect")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
