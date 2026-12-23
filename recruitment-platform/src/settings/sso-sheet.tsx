"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, Input, Label, NativeSelect, Sheet, SheetContent, Textarea } from "@hirevion/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { listRoles } from "@/admin/api";
import { useAdminProblem } from "@/admin/problems";
import { keys } from "@/admin/queries";
import {
  type SsoConnection,
  type SsoConnectionBody,
  saveSsoConnection,
} from "@/admin/security/api";
import { useStepUp } from "@/admin/step-up";
import { fieldErrors } from "@/data/problems";
import { SwitchField } from "./fields";

const PROVIDERS = ["entra", "oidc", "saml"] as const;
type Provider = (typeof PROVIDERS)[number];
type TextField =
  | "name"
  | "tenant_id"
  | "issuer"
  | "client_id"
  | "client_secret"
  | "metadata_xml"
  | "email_attribute"
  | "role_claim";

let made = 0;

/** Connects the organisation's identity provider, or changes the connection. The secret is
 * write-only: left empty, the stored one stays. */
export function SsoSheet({
  connection,
  only,
  onClose,
  onSaved,
}: {
  connection: SsoConnection | null;
  /** Members may only sign in with it, so switching it off locks them out. */
  only: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useTranslations("settings.security.connection");
  const roleNames = useTranslations("roles");
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const id = useId();
  const roles = useQuery({ queryKey: keys.roles, queryFn: listRoles });
  const [provider, setProvider] = useState<Provider>(
    PROVIDERS.find((one) => one === connection?.provider) ?? "entra",
  );
  const [values, setValues] = useState<Record<TextField, string>>({
    name: connection?.name ?? "",
    tenant_id: connection?.tenant_id ?? "",
    issuer: connection?.provider === "oidc" ? connection.issuer : "",
    client_id: connection?.client_id ?? "",
    client_secret: "",
    metadata_xml: "",
    email_attribute: connection?.email_attribute ?? "",
    role_claim: connection?.role_claim ?? "",
  });
  const [enabled, setEnabled] = useState(connection?.enabled ?? true);
  const [jit, setJit] = useState(connection?.jit_enabled ?? true);
  const [defaultRole, setDefaultRole] = useState(connection?.default_role_id ?? "");
  const [mapping, setMapping] = useState(() =>
    Object.entries(connection?.role_mapping ?? {}).map(([value, role]) => ({
      key: ++made,
      value,
      role,
    })),
  );
  const [tried, setTried] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);

  // The stored secret stays only while the provider is the same one. SAML's certificates come
  // from its metadata, which the API doesn't give back: a change needs it again.
  const same = connection?.provider === provider;
  const needed: TextField[] =
    provider === "entra"
      ? ["name", "tenant_id", "client_id", ...(same ? [] : (["client_secret"] as const))]
      : provider === "oidc"
        ? ["name", "issuer", "client_id", ...(same ? [] : (["client_secret"] as const))]
        : ["name", "metadata_xml"];
  const missing = needed.filter((name) => values[name].trim() === "");
  const rows = mapping.filter((row) => row.value.trim() && row.role);
  const claimMissing = rows.length > 0 && values.role_claim.trim() === "";

  const save = useMutation({
    mutationFn: () => {
      const text = (name: TextField) => values[name].trim() || null;
      const saml = provider === "saml";
      const body: SsoConnectionBody = {
        provider,
        name: values.name.trim(),
        tenant_id: provider === "entra" ? text("tenant_id") : null,
        issuer: provider === "oidc" ? text("issuer") : null,
        client_id: saml ? null : text("client_id"),
        client_secret: saml ? null : text("client_secret"),
        metadata_xml: saml ? text("metadata_xml") : null,
        sso_url: null,
        certificates: [],
        email_attribute: saml ? text("email_attribute") : null,
        enabled,
        jit_enabled: jit,
        default_role_id: defaultRole || null,
        role_claim: text("role_claim"),
        role_mapping: Object.fromEntries(rows.map((row) => [row.value.trim(), row.role])),
      };
      return withStepUp(() => saveSsoConnection(body));
    },
    onSuccess: onSaved,
    onError: (error) => {
      // What the provider's settings are refused for is about this form, so it stays on it.
      if (isApiProblem(error) && error.code !== "step-up-required" && error.status < 500) {
        setRefused(problems.message(error) ?? Object.values(fieldErrors(error))[0] ?? error.title);
      } else problems.show(error);
    },
  });

  const set = (name: TextField, value: string) => setValues((now) => ({ ...now, [name]: value }));
  const field = (
    name: TextField,
    { hint, type = "text", long = false }: { hint?: string; type?: string; long?: boolean } = {},
  ) => {
    const wrong = tried && missing.includes(name);
    const props = {
      id: `${id}-${name}`,
      value: values[name],
      "aria-invalid": wrong || undefined,
      "aria-describedby": wrong || hint ? `${id}-${name}-note` : undefined,
    };
    return (
      <div className="grid gap-1.5">
        <Label htmlFor={props.id}>{t(`fields.${name}`)}</Label>
        {long ? (
          <Textarea
            {...props}
            rows={5}
            className="font-mono text-xs"
            onChange={(event) => set(name, event.target.value)}
          />
        ) : (
          <Input
            {...props}
            type={type}
            autoComplete={type === "password" ? "new-password" : "off"}
            onChange={(event) => set(name, event.target.value)}
          />
        )}
        {wrong || hint ? (
          <p
            id={`${id}-${name}-note`}
            className={wrong ? "text-danger text-xs" : "text-muted-foreground text-xs"}
          >
            {wrong ? t("needed") : hint}
          </p>
        ) : null}
      </div>
    );
  };
  const roleOptions = (roles.data ?? []).map((role) => ({
    value: role.id,
    label:
      role.key && roleNames.has(role.key as "recruiter")
        ? roleNames(role.key as "recruiter")
        : role.name,
  }));

  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    setRefused(null);
    if (missing.length === 0 && !claimMissing) save.mutate();
  }

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent
        title={connection ? t("changeTitle") : t("title")}
        description={t("lead")}
        closeLabel={t("cancel")}
        className="w-[min(36rem,100vw)]"
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-5 text-sm">
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-provider`}>{t("provider")}</Label>
            <NativeSelect
              id={`${id}-provider`}
              value={provider}
              onChange={(event) => setProvider(event.target.value as Provider)}
              options={PROVIDERS.map((one) => ({ value: one, label: t(`providers.${one}`) }))}
            />
          </div>
          {field("name", { hint: t("nameHint") })}
          {provider === "entra" ? field("tenant_id") : null}
          {provider === "oidc" ? field("issuer", { hint: t("issuerHint") }) : null}
          {provider === "saml" ? (
            <>
              {field("metadata_xml", {
                long: true,
                hint: same ? t("metadataAgain") : t("metadataHint"),
              })}
              {field("email_attribute", { hint: t("emailHint") })}
            </>
          ) : (
            <>
              {field("client_id")}
              {field("client_secret", {
                type: "password",
                ...(same ? { hint: t("secretKept") } : {}),
              })}
            </>
          )}
          <SwitchField
            label={t("enabled")}
            hint={only && !enabled ? t("offLocksOut") : undefined}
            checked={enabled}
            onChange={setEnabled}
          />
          <SwitchField label={t("jit")} hint={t("jitHint")} checked={jit} onChange={setJit} />
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-role`}>{t("defaultRole")}</Label>
            <NativeSelect
              id={`${id}-role`}
              value={defaultRole}
              onChange={(event) => setDefaultRole(event.target.value)}
              options={[{ value: "", label: t("usualRole") }, ...roleOptions]}
            />
          </div>
          <fieldset className="grid gap-3">
            <legend className="mb-1 font-medium">{t("mapping")}</legend>
            <p className="text-muted-foreground text-xs">{t("mappingHint")}</p>
            {field("role_claim")}
            {tried && claimMissing ? (
              <p role="alert" className="text-danger text-xs">
                {t("claimNeeded")}
              </p>
            ) : null}
            {mapping.map((row, index) => (
              <div key={row.key} className="flex items-end gap-2">
                <div className="grid flex-1 gap-1.5">
                  <Label htmlFor={`${id}-value-${row.key}`}>
                    {t("mappingValue", { number: index + 1 })}
                  </Label>
                  <Input
                    id={`${id}-value-${row.key}`}
                    value={row.value}
                    maxLength={200}
                    onChange={(event) =>
                      setMapping((all) =>
                        all.map((one) =>
                          one.key === row.key ? { ...one, value: event.target.value } : one,
                        ),
                      )
                    }
                  />
                </div>
                <div className="grid flex-1 gap-1.5">
                  <Label htmlFor={`${id}-to-${row.key}`}>
                    {t("mappingRole", { number: index + 1 })}
                  </Label>
                  <NativeSelect
                    id={`${id}-to-${row.key}`}
                    value={row.role}
                    onChange={(event) =>
                      setMapping((all) =>
                        all.map((one) =>
                          one.key === row.key ? { ...one, role: event.target.value } : one,
                        ),
                      )
                    }
                    options={[{ value: "", label: t("chooseRole") }, ...roleOptions]}
                  />
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  aria-label={t("removeMapping", { number: index + 1 })}
                  onClick={() => setMapping((all) => all.filter((one) => one.key !== row.key))}
                >
                  <Trash2 className="size-4" aria-hidden />
                </Button>
              </div>
            ))}
            <Button
              type="button"
              variant="secondary"
              className="justify-self-start"
              onClick={() => setMapping((all) => [...all, { key: ++made, value: "", role: "" }])}
            >
              <Plus className="size-4" aria-hidden />
              {t("addMapping")}
            </Button>
          </fieldset>
          {refused ? (
            <p role="alert" className="rounded-lg bg-danger-subtle p-3 text-danger">
              {refused}
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {t("save")}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  );
}
