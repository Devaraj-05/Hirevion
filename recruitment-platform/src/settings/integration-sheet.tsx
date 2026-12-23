"use client";

import { isApiProblem } from "@hirevion/api-client";
import {
  Button,
  Input,
  Label,
  NativeSelect,
  Sheet,
  SheetContent,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type FormEvent, type ReactNode, useId, useState } from "react";
import {
  createIntegration,
  type IntegrationView,
  integrationKeys,
  testIntegration,
  updateIntegration,
} from "@/admin/integrations/api";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import { fieldErrors } from "@/data/problems";
import { SwitchField } from "./fields";
import {
  type DraftProblem,
  draftFrom,
  draftProblems,
  emptyDraft,
  givesSecrets,
  type IntegrationDraft,
  integrationBody,
  PROVIDERS,
  VENDORS,
} from "./integration-form";

/** Connects an ATS, or changes a connection. The credentials are write-only: for a connection that
 * has them the boxes start empty, and leaving them empty keeps them. Once saved, the connection is
 * tested, and its card says what works. */
export function IntegrationSheet({ row, onClose }: { row?: IntegrationView; onClose: () => void }) {
  const t = useTranslations("admin.integrations");
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const id = useId();
  const [draft, setDraft] = useState<IntegrationDraft>(() => (row ? draftFrom(row) : emptyDraft()));
  const [tried, setTried] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const vendor = VENDORS[draft.provider];
  const stored = Boolean(row?.has_secrets);
  const wrong = draftProblems(draft, stored);
  const set = (part: Partial<IntegrationDraft>) => setDraft((now) => ({ ...now, ...part }));

  const save = useMutation({
    mutationFn: () => {
      const { provider, name, config, secrets } = integrationBody(draft, row?.config);
      return withStepUp(() =>
        row
          ? updateIntegration(row.id, {
              name,
              config,
              ...(givesSecrets(draft) ? { secrets } : {}),
            })
          : createIntegration({ provider, name, config, secrets }),
      );
    },
    onSuccess: (saved) => {
      toast.success(row ? t("changed") : t("connected"), {});
      void queryClient.invalidateQueries({ queryKey: integrationKeys.all });
      // The card shows how it went, whatever the answer.
      void queryClient.prefetchQuery({
        queryKey: integrationKeys.test(saved.id),
        queryFn: () => testIntegration(saved.id),
        retry: false,
      });
      onClose();
    },
    onError: (error) => {
      if (isApiProblem(error) && error.status === 422) {
        setRefused(problems.message(error) ?? Object.values(fieldErrors(error))[0] ?? error.title);
      } else problems.show(error);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    setRefused(null);
    if (wrong.length === 0) save.mutate();
  }

  const field = (
    key: string,
    label: string,
    problem: DraftProblem | null,
    hint: string | null,
    input: (props: {
      id: string;
      "aria-invalid": true | undefined;
      "aria-describedby": string | undefined;
    }) => ReactNode,
  ) => {
    const bad = tried && problem !== null && wrong.includes(problem);
    const note = bad && problem ? t(`needs.${problem}`) : hint;
    return (
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-${key}`}>{label}</Label>
        {input({
          id: `${id}-${key}`,
          "aria-invalid": bad || undefined,
          "aria-describedby": note ? `${id}-${key}-note` : undefined,
        })}
        {note ? (
          <p
            id={`${id}-${key}-note`}
            className={bad ? "text-danger text-xs" : "text-muted-foreground text-xs"}
          >
            {note}
          </p>
        ) : null}
      </div>
    );
  };
  const kept = stored ? t("secretKept") : null;

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent
        title={row ? t("changeTitle", { name: row.name }) : t("connectTitle")}
        description={t("connectLead")}
        closeLabel={t("cancel")}
        className="w-[min(34rem,100vw)]"
      >
        <form method="post" noValidate className="grid gap-5 text-sm" onSubmit={submit}>
          {row
            ? null
            : field("provider", t("provider"), null, null, (props) => (
                <NativeSelect
                  {...props}
                  value={draft.provider}
                  onChange={(event) =>
                    set({ ...emptyDraft(), provider: event.target.value, name: draft.name })
                  }
                  options={PROVIDERS.map((value) => ({
                    value,
                    label: t(`providers.${value as "greenhouse"}`),
                  }))}
                />
              ))}
          {vendor ? (
            <p className="rounded-lg bg-muted p-3 text-muted-foreground">
              {t(`howTo.${draft.provider as "greenhouse"}`)}
            </p>
          ) : null}
          {field("name", t("name"), "name", t("nameHint"), (props) => (
            <Input
              {...props}
              value={draft.name}
              maxLength={80}
              onChange={(event) => set({ name: event.target.value })}
            />
          ))}
          {field(
            "url",
            vendor && !vendor.baseRequired ? t("baseUrlOptional") : t("baseUrl"),
            "baseUrl",
            row ? t("baseUrlMoves") : null,
            (props) => (
              <Input
                {...props}
                type="url"
                value={draft.baseUrl}
                placeholder="https://"
                onChange={(event) => set({ baseUrl: event.target.value })}
              />
            ),
          )}
          {vendor?.extra
            ? field("extra", t(`extra.${vendor.extra}`), "extra", null, (props) => (
                <Input
                  {...props}
                  value={draft.extra}
                  onChange={(event) => set({ extra: event.target.value })}
                />
              ))
            : null}
          {vendor
            ? null
            : field("scheme", t("auth"), null, null, (props) => (
                <NativeSelect
                  {...props}
                  value={draft.scheme}
                  onChange={(event) =>
                    set({ scheme: event.target.value as IntegrationDraft["scheme"] })
                  }
                  options={[
                    { value: "bearer", label: t("bearer") },
                    { value: "header", label: t("header") },
                  ]}
                />
              ))}
          {!vendor && draft.scheme === "header"
            ? field("header", t("headerName"), "header", null, (props) => (
                <Input
                  {...props}
                  value={draft.header}
                  onChange={(event) => set({ header: event.target.value })}
                />
              ))
            : null}
          {field(
            "token",
            vendor?.login === "oauth_refresh" || vendor?.login === "oauth_client"
              ? t("clientId")
              : vendor?.login === "user_password"
                ? t(draft.provider === "successfactors" ? "usernameSf" : "username")
                : vendor
                  ? t("apiKey")
                  : t("token"),
            "token",
            kept,
            (props) => (
              <Input
                {...props}
                type={vendor && vendor.login !== "api_key" ? "text" : "password"}
                autoComplete="off"
                value={draft.token}
                onChange={(event) => set({ token: event.target.value })}
              />
            ),
          )}
          {vendor && vendor.login !== "api_key"
            ? field(
                "password",
                vendor.login === "user_password" ? t("password") : t("clientSecret"),
                "password",
                null,
                (props) => (
                  <Input
                    {...props}
                    type="password"
                    autoComplete="new-password"
                    value={draft.password}
                    onChange={(event) => set({ password: event.target.value })}
                  />
                ),
              )
            : null}
          {vendor?.login === "oauth_refresh"
            ? field("refresh", t("refreshToken"), "refresh", null, (props) => (
                <Input
                  {...props}
                  type="password"
                  autoComplete="new-password"
                  value={draft.refresh}
                  onChange={(event) => set({ refresh: event.target.value })}
                />
              ))
            : null}
          {vendor?.query
            ? field("query", t("query"), "query", t("queryHint"), (props) => (
                <Textarea
                  {...props}
                  rows={6}
                  spellCheck={false}
                  className="font-mono text-xs"
                  value={draft.query}
                  onChange={(event) => set({ query: event.target.value })}
                />
              ))
            : null}
          {vendor?.writeBack ? (
            <SwitchField
              label={t("writeBack")}
              checked={draft.writeBack}
              onChange={(writeBack) => set({ writeBack })}
            />
          ) : null}
          {vendor?.writeAs
            ? field("writeAs", t("writeAs"), null, t("writeAsHint"), (props) => (
                <Input
                  {...props}
                  value={draft.writeAs}
                  onChange={(event) => set({ writeAs: event.target.value })}
                />
              ))
            : null}
          {vendor
            ? null
            : field("mapping", t("mapping"), "mapping", t("mappingHint"), (props) => (
                <Textarea
                  {...props}
                  rows={14}
                  spellCheck={false}
                  className="font-mono text-xs"
                  value={draft.mapping}
                  onChange={(event) => set({ mapping: event.target.value })}
                />
              ))}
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
              {row ? t("save") : t("connect")}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  );
}
