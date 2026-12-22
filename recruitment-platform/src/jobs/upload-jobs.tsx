"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, Label, RadioGroup, RadioItem, Sheet, SheetContent, Textarea } from "@hirevion/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, ClipboardPaste, LoaderCircle, Plus } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { FileDrop } from "@/ui/file-drop";
import { getJob, importJob, importJobText, type Job } from "./api";
import { keys } from "./queries";

/** Every format a job description is read from (C8-23, ADR-0080). */
export const DESCRIPTION_ACCEPT =
  ".pdf,.doc,.docx,.rtf,.odt,.html,.htm,.txt,.md,.png,.jpg,.jpeg,.tif,.tiff";
/** A description that is no longer being read. */
export const DESCRIPTION_FINAL = new Set(["parsed", "failed", "quarantined"]);
const PARALLEL = 3;
const POLL_MS = 2_000;
const PARAM = "upload";
/** The sheet's two ways in: files (`?upload=1`) or pasted text (`?upload=paste`). */
const MODES = { files: "1", paste: "paste" } as const;
type Mode = keyof typeof MODES;
/** Why a description was refused at the door, in words (anything else is shown as the API
 * said it). */
const REJECTIONS = [
  "empty",
  "too-large",
  "unsupported-type",
  "archive-bomb",
  "unreadable",
  "too-long",
] as const;
/** How much of a pasted description's first line names it in the list. */
const PASTED_NAME_MAX = 60;

/** Whether the sheet is open, and for files or pasted text, lives in the URL (`?upload=`), so
 * the header's buttons and the empty list's open the one sheet the list keeps. */
export function useUploadSheet() {
  const search = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  function go(mode: Mode | null) {
    const params = new URLSearchParams(search.toString());
    if (mode) params.set(PARAM, MODES[mode]);
    else params.delete(PARAM);
    const query = params.toString();
    router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
  }
  const value = search.get(PARAM);
  return {
    isOpen: value === MODES.files || value === MODES.paste,
    mode: (value === MODES.paste ? "paste" : "files") as Mode,
    open: (mode: Mode = "files") => go(mode),
    close: () => go(null),
  };
}

/** Files chosen with an Upload job button, on their way to the sheet that sends them. The
 * button sits in the page header and the sheet with the list, so they meet here. */
let receiver: ((files: File[]) => void) | null = null;
let waiting: File[] = [];

function handOver(files: File[]) {
  if (receiver) receiver(files);
  else waiting = [...waiting, ...files];
}

/** Upload job (the header's, and the empty list's): opens the file manager straight away; the
 * files chosen open the sheet, which sends them and follows each one. */
export function UploadJobsButton() {
  const t = useTranslations("jobs.upload");
  const sheet = useUploadSheet();
  const picker = useRef<HTMLInputElement>(null);
  return (
    <>
      <Button onClick={() => picker.current?.click()}>
        <Plus className="size-4" aria-hidden />
        {t("action")}
      </Button>
      <input
        ref={picker}
        type="file"
        multiple
        accept={DESCRIPTION_ACCEPT}
        aria-label={t("picker")}
        hidden
        onChange={(event) => {
          const files = [...(event.target.files ?? [])];
          event.target.value = "";
          if (files.length === 0) return;
          handOver(files);
          sheet.open();
        }}
      />
    </>
  );
}

/** Paste description: opens the sheet ready for a job description's text. */
export function PasteJobButton() {
  const t = useTranslations("jobs.upload");
  const sheet = useUploadSheet();
  return (
    <Button variant="secondary" onClick={() => sheet.open("paste")}>
      <ClipboardPaste className="size-4" aria-hidden />
      {t("pasteAction")}
    </Button>
  );
}

/** Both ways to add jobs, for the page header and the empty list. */
export function NewJobButtons() {
  return (
    <div className="flex flex-wrap justify-center gap-2">
      <PasteJobButton />
      <UploadJobsButton />
    </div>
  );
}

/** A pasted description's name in the list: its first line, shortened. */
function pastedName(text: string): string {
  const line =
    text
      .split("\n")
      .find((row) => row.trim())
      ?.trim() ?? "";
  return line.length > PASTED_NAME_MAX ? `${line.slice(0, PASTED_NAME_MAX).trimEnd()}…` : line;
}

interface Upload {
  id: string;
  name: string;
  state: "queued" | "sending" | "sent" | "refused";
  jobId?: string;
  reason?: string;
}

/** New jobs (C8-24, C8-31): one job per file, or one from pasted text. Each shows being sent,
 * then its description being read, then the job it became, or why it was refused. */
export function UploadJobsSheet() {
  const t = useTranslations("jobs.upload");
  const sheet = useUploadSheet();
  const queryClient = useQueryClient();
  const id = useId();
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [text, setText] = useState("");
  const [textError, setTextError] = useState<string | null>(null);
  const sendChosen = useRef<(files: File[]) => void>(() => {});
  useEffect(() => {
    sendChosen.current = (files) => void send(files);
  });
  useEffect(() => {
    receiver = (files) => sendChosen.current(files);
    const early = waiting;
    waiting = [];
    if (early.length > 0) sendChosen.current(early);
    return () => {
      receiver = null;
    };
  }, []);

  function update(id: string, changes: Partial<Upload>) {
    setUploads((previous) =>
      previous.map((upload) => (upload.id === id ? { ...upload, ...changes } : upload)),
    );
  }

  function reasonOf(error: unknown): string {
    if (!isApiProblem(error)) return t("networkFailed");
    return (REJECTIONS as readonly string[]).includes(error.code)
      ? t(`rejections.${error.code as (typeof REJECTIONS)[number]}`)
      : (error.detail ?? error.title);
  }

  async function send(files: File[]) {
    const queued = files.map((file) => ({
      id: crypto.randomUUID(),
      key: crypto.randomUUID(),
      file,
    }));
    setUploads((previous) => [
      ...queued.map(({ id, file }) => ({ id, name: file.name, state: "queued" as const })),
      ...previous,
    ]);
    let next = 0;
    async function worker() {
      while (next < queued.length) {
        const item = queued[next++];
        if (!item) return;
        update(item.id, { state: "sending" });
        try {
          const job = await importJob(item.file, item.key);
          queryClient.setQueryData(keys.job(job.id), job);
          update(item.id, { state: "sent", jobId: job.id });
        } catch (error) {
          update(item.id, { state: "refused", reason: reasonOf(error) });
        }
        void queryClient.invalidateQueries({ queryKey: keys.list });
      }
    }
    await Promise.all(Array.from({ length: Math.min(PARALLEL, queued.length) }, worker));
  }

  async function sendText(event: FormEvent) {
    event.preventDefault();
    const description = text.trim();
    if (!description) {
      setTextError(t("pasteRequired"));
      return;
    }
    setTextError(null);
    setText("");
    const upload = { id: crypto.randomUUID(), key: crypto.randomUUID() };
    setUploads((previous) => [
      { id: upload.id, name: pastedName(description) || t("pasted"), state: "sending" },
      ...previous,
    ]);
    try {
      const job = await importJobText(description, upload.key);
      queryClient.setQueryData(keys.job(job.id), job);
      update(upload.id, { state: "sent", jobId: job.id });
    } catch (error) {
      update(upload.id, { state: "refused", reason: reasonOf(error) });
    }
    void queryClient.invalidateQueries({ queryKey: keys.list });
  }

  return (
    <Sheet open={sheet.isOpen} onOpenChange={(open) => (open ? undefined : sheet.close())}>
      <SheetContent
        title={t("title")}
        description={t("description")}
        closeLabel={t("close")}
        className="w-[min(30rem,100vw)]"
        footer={
          <Button variant="secondary" onClick={sheet.close}>
            {t("done")}
          </Button>
        }
      >
        <div className="grid gap-5">
          <RadioGroup
            value={sheet.mode}
            aria-label={t("how")}
            onValueChange={(next) => sheet.open(next as Mode)}
            className="flex flex-wrap gap-4"
          >
            {(["files", "paste"] as const).map((option) => (
              <div key={option} className="flex items-center gap-2">
                <RadioItem id={`${id}-${option}`} value={option} />
                <Label htmlFor={`${id}-${option}`} className="font-normal">
                  {t(`modes.${option}`)}
                </Label>
              </div>
            ))}
          </RadioGroup>
          {sheet.mode === "files" ? (
            <FileDrop
              label={t("zone")}
              hint={t("hint")}
              accept={DESCRIPTION_ACCEPT}
              onFiles={(files) => void send(files)}
            />
          ) : (
            <form
              method="post"
              noValidate
              onSubmit={(event) => void sendText(event)}
              className="grid gap-3"
            >
              <div className="grid gap-1.5">
                <Label htmlFor={`${id}-text`}>{t("text")}</Label>
                <Textarea
                  id={`${id}-text`}
                  rows={12}
                  value={text}
                  aria-invalid={textError ? true : undefined}
                  aria-describedby={textError ? `${id}-text-error` : `${id}-text-hint`}
                  onChange={(event) => setText(event.target.value)}
                />
                {textError ? (
                  <p id={`${id}-text-error`} role="alert" className="text-danger text-xs">
                    {textError}
                  </p>
                ) : (
                  <p id={`${id}-text-hint`} className="text-muted-foreground text-xs">
                    {t("textHint")}
                  </p>
                )}
              </div>
              <Button type="submit" className="w-fit">
                {t("create")}
              </Button>
            </form>
          )}
          {uploads.length > 0 ? (
            <section aria-labelledby="upload-jobs-list" className="grid gap-2">
              <h3 id="upload-jobs-list" className="font-medium text-sm">
                {t("list")}
              </h3>
              <ul className="surface-card divide-y divide-separator" aria-live="polite">
                {uploads.map((upload) => (
                  <UploadRow key={upload.id} upload={upload} />
                ))}
              </ul>
            </section>
          ) : null}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function UploadRow({ upload }: { upload: Upload }) {
  const t = useTranslations("jobs.upload");
  const job = useQuery({
    queryKey: keys.job(upload.jobId ?? ""),
    queryFn: () => getJob(upload.jobId ?? ""),
    enabled: Boolean(upload.jobId),
    refetchInterval: (query) => (reading(query.state.data) ? POLL_MS : false),
  });

  let icon = <LoaderCircle className="size-4 animate-spin text-muted-foreground" aria-hidden />;
  let detail: React.ReactNode = t(upload.state === "queued" ? "queued" : "sending");
  if (upload.state === "refused") {
    icon = <CircleAlert className="size-4 text-danger" aria-hidden />;
    detail = <span className="text-danger">{t("refused", { reason: upload.reason ?? "" })}</span>;
  } else if (upload.state === "sent" && job.data) {
    const status = job.data.description_status;
    if (reading(job.data)) {
      detail = t("reading");
    } else if (status === "parsed") {
      icon = <CircleCheck className="size-4 text-success" aria-hidden />;
      detail = (
        <Link href={`/jobs/${job.data.id}`} className="text-accent hover:underline">
          {t("open", { title: job.data.title })}
        </Link>
      );
    } else {
      icon = <CircleAlert className="size-4 text-warning" aria-hidden />;
      const code = status === "quarantined" ? "quarantined" : "failed";
      detail = (
        <Link href={`/jobs/${job.data.id}`} className="text-warning hover:underline">
          {t(code, { reference: job.data.reference })}
        </Link>
      );
    }
  } else if (upload.state === "sent") {
    detail = t("reading");
  }

  return (
    <li className="flex items-start gap-3 px-4 py-3 text-sm">
      <span className="mt-0.5 shrink-0">{icon}</span>
      <div className="grid min-w-0 gap-0.5">
        <span className="truncate font-medium">{upload.name}</span>
        <span className="text-muted-foreground text-xs">{detail}</span>
      </div>
    </li>
  );
}

function reading(job: Job | undefined): boolean {
  const status = job?.description_status;
  return Boolean(status && !DESCRIPTION_FINAL.has(status));
}
