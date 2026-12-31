"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, Checkbox, Input, Label, Sheet, SheetContent, toast } from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import {
  createWebhook,
  updateWebhook,
  type WebhookSecret,
  type WebhookView,
  webhookKeys,
} from "@/admin/webhooks/api";
import { fieldErrors } from "@/data/problems";

const GROUPS = {
  candidates: ["candidate", "application", "screening"],
  interviews: ["interview"],
  results: ["evaluation", "report"],
} as const;
type Group = keyof typeof GROUPS;

/** The messages can't have a dot in a key: `report.ready` is `report_ready` there. */
export const eventKey = (event: string) => event.replace(".", "_") as "report_ready";

/** Adds an address, or changes one. A new one's signing secret goes to `onCreated`, to be shown
 * this once. */
export function WebhookSheet({
  row,
  events,
  onCreated,
  onClose,
}: {
  row?: WebhookView;
  events: string[];
  onCreated: (created: WebhookSecret) => void;
  onClose: () => void;
}) {
  const t = useTranslations("admin.webhooks");
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const id = useId();
  const [name, setName] = useState(row?.name ?? "");
  const [url, setUrl] = useState(row?.url ?? "");
  const [chosen, setChosen] = useState<string[]>(row?.events ?? []);
  const [tried, setTried] = useState(false);
  const [refused, setRefused] = useState<Record<string, string>>({});
  const wrong: Record<string, string> = {
    ...(name.trim() ? {} : { name: t("nameNeeded") }),
    ...(/^https?:\/\/\S+$/i.test(url.trim()) ? {} : { url: t("urlNeeded") }),
    ...(chosen.length > 0 ? {} : { events: t("eventsNeeded") }),
  };
  const shown = (field: string) => (tried ? wrong[field] : undefined) ?? refused[field];

  const save = useMutation({
    mutationFn: async (): Promise<WebhookSecret | null> => {
      const body = { name: name.trim(), url: url.trim(), events: chosen };
      if (!row) return withStepUp(() => createWebhook(body));
      await withStepUp(() => updateWebhook(row.id, body));
      return null;
    },
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: webhookKeys.all });
      if (created) onCreated(created);
      else toast.success(t("changed"), {});
      onClose();
    },
    onError: (error) => {
      const fields = isApiProblem(error) ? fieldErrors(error) : {};
      const [first] = Object.keys(fields);
      if (first)
        setRefused({ [first]: problems.message(error) ?? fields[first] ?? t("nameNeeded") });
      else problems.show(error);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    setRefused({});
    if (Object.keys(wrong).length === 0) save.mutate();
  }
  const note = (field: string, hint?: string) => {
    const problem = shown(field);
    return problem || hint ? (
      <p
        id={`${id}-${field}-note`}
        className={problem ? "text-danger text-xs" : "text-muted-foreground text-xs"}
      >
        {problem ?? hint}
      </p>
    ) : null;
  };
  const tick = (event: string, on: boolean) =>
    setChosen((now) => (on ? [...now, event] : now.filter((one) => one !== event)));

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent
        title={row ? t("changeTitle", { name: row.name }) : t("newTitle")}
        description={t("newLead")}
        closeLabel={t("cancel")}
        className="w-[min(34rem,100vw)]"
      >
        <form method="post" noValidate className="grid gap-5 text-sm" onSubmit={submit}>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-name`}>{t("name")}</Label>
            <Input
              id={`${id}-name`}
              value={name}
              maxLength={80}
              aria-invalid={Boolean(shown("name")) || undefined}
              aria-describedby={shown("name") ? `${id}-name-note` : undefined}
              onChange={(event) => setName(event.target.value)}
            />
            {note("name")}
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-url`}>{t("url")}</Label>
            <Input
              id={`${id}-url`}
              type="url"
              inputMode="url"
              autoComplete="off"
              spellCheck={false}
              value={url}
              placeholder="https://"
              aria-invalid={Boolean(shown("url")) || undefined}
              aria-describedby={`${id}-url-note`}
              onChange={(event) => setUrl(event.target.value)}
            />
            {note("url", t("urlHint"))}
          </div>
          <fieldset
            className="grid gap-4"
            aria-describedby={shown("events") ? `${id}-events-note` : undefined}
          >
            <legend className="font-medium">{t("events")}</legend>
            {(Object.keys(GROUPS) as Group[]).map((group) => {
              const inside = events.filter((event) =>
                (GROUPS[group] as readonly string[]).includes(event.split(".")[0] ?? ""),
              );
              const all = inside.every((event) => chosen.includes(event));
              return (
                <div key={group} className="grid gap-2">
                  <div className="flex items-center justify-between gap-3">
                    <h3 className="text-muted-foreground">{t(`groups.${group}`)}</h3>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      aria-label={t(all ? "noneOf" : "allOf", { group: t(`groups.${group}`) })}
                      onClick={() =>
                        setChosen((now) => [
                          ...now.filter((one) => !inside.includes(one)),
                          ...(all ? [] : inside),
                        ])
                      }
                    >
                      {all ? t("none") : t("all")}
                    </Button>
                  </div>
                  {inside.map((event) => (
                    <label
                      key={event}
                      htmlFor={`${id}-${event}`}
                      className="flex items-start gap-2.5"
                    >
                      <Checkbox
                        id={`${id}-${event}`}
                        className="mt-0.5"
                        checked={chosen.includes(event)}
                        onCheckedChange={(checked) => tick(event, checked === true)}
                      />
                      <span className="grid">
                        {t(`eventNames.${eventKey(event)}`)}
                        <span className="font-mono text-muted-foreground text-xs">{event}</span>
                      </span>
                    </label>
                  ))}
                </div>
              );
            })}
            {note("events")}
          </fieldset>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {row ? t("save") : t("create")}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  );
}
