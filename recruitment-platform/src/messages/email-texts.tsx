"use client";

import {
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
import { Plus } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useRef, useState } from "react";
import { useRequestKeys } from "@/data/idempotency";
import { QueryFailed } from "@/data/query-failed";
import { SettingsSection } from "@/settings/settings-section";
import {
  archiveTemplate,
  BODY_MAX,
  createTemplate,
  listTemplates,
  listTemplateVersions,
  messageKeys,
  PURPOSES,
  type Purpose,
  SUBJECT_MAX,
  type TemplateItem,
  type TemplateList,
  updateTemplate,
} from "./api";
import { unknownFields } from "./email-editor";
import { useMessageProblem } from "./problems";

const NAME_MAX = 200;

interface Editing {
  item: TemplateItem | null;
  purpose: Purpose;
  name: string;
  subject: string;
  body: string;
}

/**
 * Settings > Email texts (Q42, Q112): what emails to candidates begin with. The product's own
 * texts are always there; the organisation adds its own for each purpose, and each change is kept
 * as a version. What was sent stays as it was.
 */
export function EmailTexts() {
  const t = useTranslations("emails.texts");
  const purposes = useTranslations("emails.purposes");
  const list = useQuery({ queryKey: messageKeys.templates, queryFn: listTemplates });
  const [editing, setEditing] = useState<Editing | null>(null);
  const [history, setHistory] = useState<TemplateItem | null>(null);
  const [removing, setRemoving] = useState<TemplateItem | null>(null);
  const begin = (purpose: Purpose) => {
    const standard = list.data?.defaults.find((item) => item.purpose === purpose);
    setEditing({
      item: null,
      purpose,
      name: "",
      subject: standard?.subject ?? "",
      body: standard?.body ?? "",
    });
  };
  return (
    <div className="grid gap-6">
      <p className="text-muted-foreground text-sm">{t("intro")}</p>
      {list.isError ? (
        <QueryFailed onRetry={() => void list.refetch()} />
      ) : !list.data ? (
        <Skeleton className="h-96 w-full" />
      ) : (
        PURPOSES.map((purpose) => {
          const own = list.data.items.filter((item) => item.purpose === purpose);
          const standard = list.data.defaults.find((item) => item.purpose === purpose);
          return (
            <SettingsSection key={purpose} title={purposes(purpose)} hint={t(`hints.${purpose}`)}>
              <ul className="divide-y divide-separator rounded-xl border border-border">
                {own.map((item) => (
                  <li
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
                  >
                    <span className="grid min-w-0">
                      <span className="truncate font-medium text-sm">{item.name}</span>
                      <span className="truncate text-muted-foreground text-xs">{item.subject}</span>
                    </span>
                    <span className="flex gap-1">
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={t("editNamed", { name: item.name })}
                        onClick={() => setEditing({ item, ...item })}
                      >
                        {t("edit")}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={t("versionsNamed", { name: item.name })}
                        onClick={() => setHistory(item)}
                      >
                        {t("versions")}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={t("removeNamed", { name: item.name })}
                        onClick={() => setRemoving(item)}
                      >
                        {t("remove")}
                      </Button>
                    </span>
                  </li>
                ))}
                {standard ? (
                  <li className="grid gap-1 px-4 py-3">
                    <span className="font-medium text-sm">{t("standard")}</span>
                    <details>
                      <summary className="cursor-pointer text-primary text-xs">
                        {t("readStandard")}
                      </summary>
                      <div className="mt-2 grid gap-2 rounded-lg bg-surface-muted p-3 text-sm">
                        <p className="font-medium">{standard.subject}</p>
                        <p className="whitespace-pre-wrap">{standard.body}</p>
                      </div>
                    </details>
                  </li>
                ) : null}
              </ul>
              <div>
                <Button size="sm" variant="secondary" onClick={() => begin(purpose)}>
                  <Plus className="size-4" aria-hidden />
                  {t("add")}
                </Button>
              </div>
            </SettingsSection>
          );
        })
      )}
      {editing && list.data ? (
        <TextDialog start={editing} list={list.data} onClose={() => setEditing(null)} />
      ) : null}
      {history ? <VersionsDialog item={history} onClose={() => setHistory(null)} /> : null}
      {removing ? <RemoveDialog item={removing} onClose={() => setRemoving(null)} /> : null}
    </div>
  );
}

/** A text with every field filled with a made-up value, so it can be read as a candidate would. */
function useExample() {
  const examples = useTranslations("emails.examples");
  return (text: string) =>
    text.replace(/\{\{\s*([^{}]*?)\s*\}\}/g, (whole, name: string) =>
      examples.has(name as "name") ? examples(name as "name") : whole,
    );
}

function TextDialog({
  start,
  list,
  onClose,
}: {
  start: Editing;
  list: TemplateList;
  onClose: () => void;
}) {
  const t = useTranslations("emails.texts");
  const editor = useTranslations("emails.editor");
  const names = useTranslations("emails.fields");
  const purposes = useTranslations("emails.purposes");
  const queryClient = useQueryClient();
  const problems = useMessageProblem();
  const example = useExample();
  const id = useId();
  const area = useRef<HTMLTextAreaElement>(null);
  const [value, setValue] = useState(start);
  const [refused, setRefused] = useState<string | null>(null);
  const unknown = unknownFields(`${value.subject}\n${value.body}`, list.fields);
  const empty = !value.name.trim() || !value.subject.trim() || !value.body.trim();
  const keyFor = useRequestKeys();
  const save = useMutation({
    mutationFn: () => {
      const text = {
        name: value.name.trim(),
        subject: value.subject.trim(),
        body: value.body.trim(),
      };
      return value.item
        ? updateTemplate(value.item.id, text)
        : createTemplate(
            { ...text, purpose: value.purpose },
            keyFor({ ...text, purpose: value.purpose }),
          );
    },
    onSuccess: () => {
      toast.success(t("saved"), {});
      void queryClient.invalidateQueries({ queryKey: messageKeys.templates });
      onClose();
    },
    onError: (error) => {
      const known = problems.message(error);
      if (known) setRefused(known);
      else problems.show(error);
    },
  });
  function insert(name: string) {
    const at = area.current?.selectionStart ?? value.body.length;
    const piece = `{{${name}}}`;
    setValue({ ...value, body: value.body.slice(0, at) + piece + value.body.slice(at) });
    requestAnimationFrame(() => {
      area.current?.focus();
      area.current?.setSelectionRange(at + piece.length, at + piece.length);
    });
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    setRefused(null);
    if (!empty && unknown.length === 0 && !save.isPending) save.mutate();
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        className="w-[min(60rem,calc(100vw-2rem))]"
        title={value.item ? t("editTitle", { name: value.item.name }) : t("addTitle")}
        closeLabel={t("cancel")}
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-5">
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="grid content-start gap-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="grid gap-1.5">
                  <Label htmlFor={`${id}-name`}>{t("name")}</Label>
                  <Input
                    id={`${id}-name`}
                    value={value.name}
                    maxLength={NAME_MAX}
                    placeholder={t("nameHint")}
                    onChange={(event) => setValue({ ...value, name: event.target.value })}
                  />
                </div>
                <div className="grid gap-1.5">
                  <Label htmlFor={`${id}-purpose`}>{t("purpose")}</Label>
                  <NativeSelect
                    id={`${id}-purpose`}
                    value={value.purpose}
                    disabled={value.item !== null}
                    onChange={(event) =>
                      setValue({ ...value, purpose: event.target.value as Purpose })
                    }
                    options={PURPOSES.map((purpose) => ({
                      value: purpose,
                      label: purposes(purpose),
                    }))}
                  />
                </div>
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor={`${id}-subject`}>{editor("subject")}</Label>
                <Input
                  id={`${id}-subject`}
                  value={value.subject}
                  maxLength={SUBJECT_MAX}
                  onChange={(event) => setValue({ ...value, subject: event.target.value })}
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor={`${id}-body`}>{editor("text")}</Label>
                <Textarea
                  ref={area}
                  id={`${id}-body`}
                  rows={12}
                  maxLength={BODY_MAX}
                  value={value.body}
                  aria-invalid={unknown.length > 0 ? true : undefined}
                  aria-describedby={unknown.length > 0 ? `${id}-unknown` : undefined}
                  onChange={(event) => setValue({ ...value, body: event.target.value })}
                />
                {unknown.length > 0 ? (
                  <p id={`${id}-unknown`} role="alert" className="text-danger text-xs">
                    {editor("unknown", {
                      count: unknown.length,
                      names: unknown.map((n) => `{{${n}}}`).join(", "),
                    })}
                  </p>
                ) : null}
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-muted-foreground text-xs">{editor("insert")}</span>
                  {list.fields.map((name) => (
                    <Button
                      key={name}
                      type="button"
                      size="sm"
                      variant="secondary"
                      className="h-7 px-2 font-normal text-xs"
                      onClick={() => insert(name)}
                    >
                      {names.has(name as "name") ? names(name as "name") : name}
                    </Button>
                  ))}
                </div>
              </div>
            </div>
            <section aria-label={t("example")} className="grid content-start gap-2.5">
              <h3 className="font-medium text-sm">{t("example")}</h3>
              <div className="grid gap-2 rounded-xl bg-surface-muted p-4 text-sm">
                <p className="break-words font-medium">{example(value.subject)}</p>
                <p className="whitespace-pre-wrap break-words">{example(value.body)}</p>
              </div>
              <p className="text-muted-foreground text-xs">{t("exampleHint")}</p>
            </section>
          </div>
          {refused ? (
            <p role="alert" className="text-danger text-sm">
              {refused}
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={empty || unknown.length > 0 || save.isPending}>
              {t("save")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function VersionsDialog({ item, onClose }: { item: TemplateItem; onClose: () => void }) {
  const t = useTranslations("emails.texts");
  const format = useFormatter();
  const versions = useQuery({
    queryKey: messageKeys.versions(item.id),
    queryFn: () => listTemplateVersions(item.id),
    gcTime: 0,
  });
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        className="w-[min(40rem,calc(100vw-2rem))]"
        title={t("versionsTitle", { name: item.name })}
        description={t("versionsLead")}
        closeLabel={t("close")}
      >
        {versions.isError ? (
          <QueryFailed onRetry={() => void versions.refetch()} />
        ) : !versions.data ? (
          <Skeleton className="h-40 w-full" />
        ) : (
          <ul className="max-h-[60dvh] divide-y divide-separator overflow-y-auto rounded-xl border border-border">
            {versions.data.map((version) => (
              <li key={version.version} className="px-4 py-3 text-sm">
                <details>
                  <summary className="cursor-pointer">
                    {t("version", {
                      number: version.version,
                      when: format.dateTime(new Date(version.created_at), {
                        dateStyle: "medium",
                        timeStyle: "short",
                      }),
                    })}
                  </summary>
                  <div className="mt-2 grid gap-2 rounded-lg bg-surface-muted p-3">
                    <p className="font-medium">{version.subject}</p>
                    <p className="whitespace-pre-wrap break-words">{version.body}</p>
                  </div>
                </details>
              </li>
            ))}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  );
}

function RemoveDialog({ item, onClose }: { item: TemplateItem; onClose: () => void }) {
  const t = useTranslations("emails.texts");
  const queryClient = useQueryClient();
  const problems = useMessageProblem();
  const remove = useMutation({
    mutationFn: () => archiveTemplate(item.id),
    onSuccess: () => {
      toast.success(t("removed"), {});
      void queryClient.invalidateQueries({ queryKey: messageKeys.templates });
      onClose();
    },
    onError: problems.show,
  });
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("removeTitle", { name: item.name })}
        description={t("removeLead")}
        closeLabel={t("cancel")}
      >
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            {t("cancel")}
          </Button>
          <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {t("remove")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
