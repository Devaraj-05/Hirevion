"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Badge, Button, Input, Label, NativeSelect, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { type ReactNode, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import {
  addSsoDomain,
  getSecurity,
  getSso,
  issueScimToken,
  removeSsoConnection,
  removeSsoDomain,
  revokeScimToken,
  type SecurityPolicy,
  type SsoSettings,
  saveSecurity,
  securityKeys,
  type VerifiedDomain,
  verifySsoDomain,
} from "@/admin/security/api";
import { useStepUp } from "@/admin/step-up";
import { QueryFailed } from "@/data/query-failed";
import { Confirm } from "./confirm";
import { SwitchField } from "./fields";
import { SaveBar } from "./save-bar";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";
import { ShownOnce } from "./shown-once";
import { SsoSheet } from "./sso-sheet";

const RULES = ["everyone", "admins", "optional"] as const;

/** Settings > Sign-in and security (D4 SP-19; ADR-0086, ADR-0087, ADR-0102): who needs two-step
 * sign-in, the organisation's own sign-in, and the accounts its directory makes. */
export function SecuritySettings() {
  const t = useTranslations("settings.security");
  const policy = useQuery({ queryKey: securityKeys.policy, queryFn: getSecurity });
  const sso = useQuery({ queryKey: securityKeys.sso, queryFn: getSso });
  return (
    <SettingsPage intro={t("intro")} query={policy}>
      {(value) => (
        <>
          <Policy value={value} hasSso={Boolean(sso.data?.connection?.enabled)} />
          {sso.isError ? (
            <QueryFailed onRetry={() => void sso.refetch()} />
          ) : sso.data ? (
            <>
              <SingleSignOn sso={sso.data} only={value.sso_only} />
              <Domains domains={sso.data.domains} />
              <Provisioning scim={sso.data.scim} />
            </>
          ) : (
            <Skeleton className="h-64 w-full" />
          )}
        </>
      )}
    </SettingsPage>
  );
}

function Policy({ value, hasSso }: { value: SecurityPolicy; hasSso: boolean }) {
  const t = useTranslations("settings.security.policy");
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const id = useId();
  const [draft, setDraft] = useState(value);
  const changed = draft.mfa !== value.mfa || draft.sso_only !== value.sso_only;
  const save = useMutation({
    mutationFn: () => withStepUp(() => saveSecurity(draft)),
    onSuccess: (saved) => {
      queryClient.setQueryData(securityKeys.policy, saved);
      setDraft(saved);
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });
  return (
    <form
      method="post"
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (changed) save.mutate();
      }}
    >
      <SettingsSection title={t("title")} hint={t("lead")}>
        <div className="grid max-w-md gap-1.5">
          <Label htmlFor={`${id}-mfa`}>{t("mfa")}</Label>
          <NativeSelect
            id={`${id}-mfa`}
            value={draft.mfa}
            aria-describedby={`${id}-mfa-note`}
            onChange={(event) =>
              setDraft((now) => ({ ...now, mfa: event.target.value as SecurityPolicy["mfa"] }))
            }
            options={RULES.map((rule) => ({ value: rule, label: t(`rules.${rule}`) }))}
          />
          <p id={`${id}-mfa-note`} className="text-muted-foreground text-xs">
            {t("mfaHint")}
          </p>
        </div>
        <SwitchField
          label={t("ssoOnly")}
          hint={hasSso || draft.sso_only ? t("ssoOnlyHint") : t("ssoFirst")}
          checked={draft.sso_only}
          disabled={!hasSso && !draft.sso_only}
          onChange={(sso_only) => setDraft((now) => ({ ...now, sso_only }))}
        />
      </SettingsSection>
      <SaveBar changed={changed} pending={save.isPending} />
    </form>
  );
}

/** A value to copy into the other system: its name and the value itself. */
function Given({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-0.5 sm:grid-cols-[12rem_1fr] sm:gap-3">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="select-all break-all font-mono text-xs leading-5">{children}</dd>
    </div>
  );
}

function SingleSignOn({
  sso,
  only,
}: {
  sso: SsoSettings /** Members have no other way in. */;
  only: boolean;
}) {
  const t = useTranslations("settings.security.sso");
  const format = useFormatter();
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const connection = sso.connection;
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: securityKeys.sso });
    void queryClient.invalidateQueries({ queryKey: securityKeys.policy });
  };
  const remove = useMutation({
    mutationFn: () => withStepUp(removeSsoConnection),
    onSuccess: () => {
      setRemoving(false);
      toast.success(t("removed"), {});
      refresh();
    },
    onError: problems.show,
  });
  return (
    <SettingsSection title={t("title")} hint={t("lead")}>
      {connection ? (
        <div className="grid gap-3 text-sm">
          <p className="flex flex-wrap items-center gap-2 font-medium">
            {connection.name}
            <Badge tone={connection.enabled ? "success" : "neutral"}>
              {connection.enabled ? t("on") : t("off")}
            </Badge>
          </p>
          <dl className="grid gap-2">
            <Given label={t("issuer")}>{connection.issuer}</Given>
            {connection.client_id ? (
              <Given label={t("clientId")}>{connection.client_id}</Given>
            ) : null}
            {connection.certificates.map((certificate) => (
              <Given key={certificate.fingerprint} label={t("certificate")}>
                {t("until", {
                  subject: certificate.subject,
                  date: format.dateTime(new Date(certificate.not_after), { dateStyle: "medium" }),
                })}
              </Given>
            ))}
          </dl>
          <p className="text-muted-foreground">{connection.jit_enabled ? t("jit") : t("noJit")}</p>
        </div>
      ) : (
        <p className="text-sm">{t("none")}</p>
      )}
      <details className="text-sm">
        <summary className="cursor-pointer text-accent">{t("ours")}</summary>
        <dl className="mt-3 grid gap-2">
          <Given label={t("callback")}>{sso.callback_url}</Given>
          <Given label={t("entityId")}>{sso.saml.entity_id}</Given>
          {sso.saml.acs_urls.map((url) => (
            <Given key={url} label={t("acs")}>
              {url}
            </Given>
          ))}
          <Given label={t("metadata")}>{sso.saml.metadata_url}</Given>
        </dl>
      </details>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" onClick={() => setEditing(true)}>
          {connection ? t("change") : t("connect")}
        </Button>
        {connection ? (
          <Button variant="ghost" onClick={() => setRemoving(true)}>
            {t("removeMore")}
          </Button>
        ) : null}
      </div>
      {editing ? (
        <SsoSheet
          connection={connection}
          only={only}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false);
            toast.success(t("saved"), {});
            refresh();
          }}
        />
      ) : null}
      {removing && connection ? (
        <Confirm
          title={t("removeTitle", { name: connection.name })}
          lead={t(only ? "removeLocksOut" : "removeLead")}
          keep={t("keep")}
          action={t("remove")}
          pending={remove.isPending}
          onClose={() => setRemoving(false)}
          onConfirm={() => remove.mutate()}
        />
      ) : null}
    </SettingsSection>
  );
}

function Domains({ domains }: { domains: VerifiedDomain[] }) {
  const t = useTranslations("settings.security.domains");
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const id = useId();
  const [domain, setDomain] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [removing, setRemoving] = useState<VerifiedDomain | null>(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: securityKeys.sso });
  const add = useMutation({
    mutationFn: () => withStepUp(() => addSsoDomain(domain.trim())),
    onSuccess: () => {
      setDomain("");
      refresh();
    },
    onError: (error) => {
      if (isApiProblem(error) && error.status < 500 && error.code !== "step-up-required") {
        setProblem(problems.message(error) ?? t("invalid"));
      } else problems.show(error);
    },
  });
  const verify = useMutation({
    mutationFn: (one: VerifiedDomain) => verifySsoDomain(one.id),
    onSuccess: () => {
      toast.success(t("verified"), {});
      refresh();
    },
    onError: problems.show,
  });
  const remove = useMutation({
    mutationFn: (one: VerifiedDomain) => withStepUp(() => removeSsoDomain(one.id)),
    onSuccess: () => {
      setRemoving(null);
      toast.success(t("removed"), {});
      refresh();
    },
    onError: problems.show,
  });
  return (
    <SettingsSection title={t("title")} hint={t("lead")}>
      {domains.length > 0 ? (
        <ul className="divide-y divide-separator text-sm">
          {domains.map((one) => (
            <li key={one.id} className="grid gap-2 py-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex flex-wrap items-center gap-2 font-medium">
                  {one.domain}
                  <Badge tone={one.verified_at ? "success" : "warning"}>
                    {one.verified_at ? t("isVerified") : t("waiting")}
                  </Badge>
                </span>
                <span className="flex gap-2">
                  {one.verified_at ? null : (
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={verify.isPending}
                      aria-label={t("checkOf", { domain: one.domain })}
                      onClick={() => verify.mutate(one)}
                    >
                      {t("check")}
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={t("removeOf", { domain: one.domain })}
                    onClick={() => setRemoving(one)}
                  >
                    {t("removeMore")}
                  </Button>
                </span>
              </div>
              {one.verified_at ? null : (
                <>
                  <p className="text-muted-foreground">{t("record")}</p>
                  <dl className="grid gap-2">
                    <Given label={t("recordName")}>{one.txt_name}</Given>
                    <Given label={t("recordValue")}>{one.txt_value}</Given>
                  </dl>
                </>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm">{t("none")}</p>
      )}
      <form
        method="post"
        noValidate
        className="grid gap-1.5"
        onSubmit={(event) => {
          event.preventDefault();
          setProblem(null);
          if (domain.trim()) add.mutate();
        }}
      >
        <Label htmlFor={`${id}-domain`}>{t("add")}</Label>
        <div className="flex gap-2">
          <Input
            id={`${id}-domain`}
            className="max-w-xs"
            placeholder="example.com"
            maxLength={253}
            value={domain}
            aria-invalid={problem ? true : undefined}
            aria-describedby={problem ? `${id}-domain-problem` : undefined}
            onChange={(event) => setDomain(event.target.value)}
          />
          <Button type="submit" variant="secondary" disabled={!domain.trim() || add.isPending}>
            {t("addButton")}
          </Button>
        </div>
        {problem ? (
          <p id={`${id}-domain-problem`} role="alert" className="text-danger text-xs">
            {problem}
          </p>
        ) : null}
      </form>
      {removing ? (
        <Confirm
          title={t("removeTitle", { domain: removing.domain })}
          lead={t("removeLead")}
          keep={t("keep")}
          action={t("remove")}
          pending={remove.isPending}
          onClose={() => setRemoving(null)}
          onConfirm={() => remove.mutate(removing)}
        />
      ) : null}
    </SettingsSection>
  );
}

function Provisioning({ scim }: { scim: SsoSettings["scim"] }) {
  const t = useTranslations("settings.security.scim");
  const format = useFormatter();
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const [shown, setShown] = useState<string | null>(null);
  const [asking, setAsking] = useState<"replace" | "revoke" | null>(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: securityKeys.sso });
  const issue = useMutation({
    mutationFn: () => withStepUp(issueScimToken),
    onSuccess: (token) => {
      setAsking(null);
      setShown(token);
      refresh();
    },
    onError: problems.show,
  });
  const revoke = useMutation({
    mutationFn: revokeScimToken,
    onSuccess: () => {
      setAsking(null);
      toast.success(t("revoked"), {});
      refresh();
    },
    onError: problems.show,
  });
  const day = (value: string) => format.dateTime(new Date(value), { dateStyle: "medium" });
  return (
    <SettingsSection title={t("title")} hint={t("lead")}>
      <dl className="grid gap-2 text-sm">
        <Given label={t("address")}>{scim.base_url}</Given>
        {scim.token ? <Given label={t("token")}>{`${scim.token.prefix}…`}</Given> : null}
      </dl>
      <p className="text-muted-foreground text-sm">
        {scim.token
          ? t("dates", {
              created: day(scim.token.created_at),
              used: scim.token.last_used_at ? day(scim.token.last_used_at) : t("never"),
            })
          : t("none")}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="secondary"
          disabled={issue.isPending}
          onClick={() => (scim.token ? setAsking("replace") : issue.mutate())}
        >
          {scim.token ? t("replaceMore") : t("make")}
        </Button>
        {scim.token ? (
          <Button variant="ghost" onClick={() => setAsking("revoke")}>
            {t("revokeMore")}
          </Button>
        ) : null}
      </div>
      {asking ? (
        <Confirm
          title={t(`${asking}Title`)}
          lead={t(`${asking}Lead`)}
          keep={t("keep")}
          action={t(asking)}
          pending={issue.isPending || revoke.isPending}
          onClose={() => setAsking(null)}
          onConfirm={() => (asking === "replace" ? issue.mutate() : revoke.mutate())}
        />
      ) : null}
      {shown ? (
        <ShownOnce
          title={t("copyTitle")}
          lead={t("copyLead")}
          label={t("token")}
          secret={shown}
          onDone={() => setShown(null)}
        />
      ) : null}
    </SettingsSection>
  );
}
