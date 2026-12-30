"use client";

import type { components } from "@hirevion/api-client";
import { Label, RadioGroup, RadioItem, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { apiClient } from "@/data/api";
import { SwitchField } from "./fields";
import { SaveBar } from "./save-bar";
import { SettingsSection } from "./settings-section";

type View = components["schemas"]["IdentityCheckSettingsView"];
type Chosen = components["schemas"]["IdentityCheckSettings"];
type Mode = Chosen["mode"];

const MODES = ["off", "photo", "photo_and_id"] as const satisfies Mode[];
const KEY = ["organization", "identity-check"] as const;

function body<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

/** Settings > Proctoring: whether candidates take a photo of themselves and of their ID before the
 * interview, for a person to compare (Q124, ADR-0162). Off until the organisation chooses it. */
export function IdentitySettings() {
  const settings = useQuery({
    queryKey: KEY,
    queryFn: async () => body((await apiClient().GET("/api/v1/organization/identity-check")).data),
  });
  return settings.data ? <Form view={settings.data} /> : null;
}

function Form({ view }: { view: View }) {
  const t = useTranslations("settings.identity");
  const problems = useAdminProblem();
  const client = useQueryClient();
  const id = useId();
  const [mode, setMode] = useState<Mode>(view.mode);
  const [aadhaar, setAadhaar] = useState(view.accept_aadhaar);
  const changed = mode !== view.mode || aadhaar !== view.accept_aadhaar;
  const save = useMutation({
    mutationFn: async (chosen: Chosen) =>
      body((await apiClient().PUT("/api/v1/organization/identity-check", { body: chosen })).data),
    onSuccess: (next) => {
      client.setQueryData(KEY, next);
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
        if (changed) save.mutate({ mode, accept_aadhaar: aadhaar });
      }}
    >
      <SettingsSection title={t("title")} hint={t("lead")}>
        <RadioGroup
          aria-label={t("title")}
          value={mode}
          onValueChange={(value) => setMode(value as Mode)}
          className="gap-3"
        >
          {MODES.map((value) => (
            <div key={value} className="flex items-start gap-2.5">
              <RadioItem
                id={`${id}-${value}`}
                value={value}
                disabled={value !== "off" && !view.can_encrypt}
                aria-describedby={`${id}-${value}-hint`}
                className="mt-0.5"
              />
              <div className="grid gap-0.5">
                <Label htmlFor={`${id}-${value}`}>{t(`modes.${value}`)}</Label>
                <p id={`${id}-${value}-hint`} className="max-w-prose text-muted-foreground text-xs">
                  {t(`hints.${value}`)}
                </p>
              </div>
            </div>
          ))}
        </RadioGroup>
        {view.can_encrypt ? null : (
          <p role="status" className="text-sm text-warning">
            {t("noKey")}
          </p>
        )}
        {mode === "photo_and_id" ? (
          <SwitchField
            label={t("aadhaar")}
            hint={t("aadhaarHint")}
            checked={aadhaar}
            onChange={setAadhaar}
          />
        ) : null}
        <SaveBar changed={changed} pending={save.isPending} label={t("save")} />
      </SettingsSection>
    </form>
  );
}
