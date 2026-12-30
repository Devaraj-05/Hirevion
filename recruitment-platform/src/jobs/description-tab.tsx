"use client";

import {
  Button,
  Checkbox,
  Input,
  Label,
  NativeSelect,
  RadioGroup,
  RadioItem,
  Skeleton,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, Download, FileText, LoaderCircle } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { PostingCard } from "@/careers/posting-card";
import { useIdempotencyKey } from "@/data/idempotency";
import { QueryFailed } from "@/data/query-failed";
import { FileDrop } from "@/ui/file-drop";
import {
  applyDescription,
  downloadHref,
  getDescription,
  type Job,
  type JobDescription,
  type JobFields,
  retryDocument,
  submitDescription,
} from "./api";
import { CriteriaPanel } from "./criteria-panel";
import { keys } from "./queries";
import { ScoringPanel } from "./scoring-panel";
import type { SkillValue } from "./skill-picker";
import { DESCRIPTION_ACCEPT, DESCRIPTION_FINAL } from "./upload-jobs";

const POLL_MS = 2_000;
const MAX_BYTES = 10 * 1024 * 1024;
const ERRORS = [
  "unreadable",
  "too-many-pages",
  "no-text",
  "ai-failed",
  "ocr-failed",
  "image-too-large",
  "budget-exceeded",
  "retries-exhausted",
] as const;
const WORK_MODELS = ["onsite", "hybrid", "remote"] as const;
const IMPORTANCES = ["required", "preferred", "optional"] as const;
type WorkModel = Exclude<JobFields["work_model"], undefined>;

/** What the pipeline found (see `hirevion_core.documents.pipeline`). */
interface Extraction {
  title: string | null;
  required_skills: { name: string; quote: string }[];
  preferred_skills: { name: string; quote: string }[];
  experience_min: number | null;
  experience_max: number | null;
  responsibilities: { text: string }[];
  qualifications: { text: string }[];
  domain: { text: string }[];
  location: string | null;
  work_model: (typeof WORK_MODELS)[number] | null;
  dropped: number;
  /** The description was longer than the AI is given, so its end wasn't read. */
  truncated?: boolean;
}

/**
 * The Job Description tab (PRD §12, C8-24). While the description is read it says how far it
 * has got; when reading fails, why, with Retry. A read description not yet in the job is
 * offered for review. Below are the job as described (its facts, skills by importance, the
 * description, responsibilities and qualifications) and the original file, to download or
 * replace. With no description yet, a drop zone or the pasted text.
 */
export function DescriptionTab({
  job,
  canEdit,
  pollMs = POLL_MS,
  active = true,
}: {
  job: Job;
  canEdit: boolean;
  pollMs?: number;
  /** False while the tab is kept mounted behind another: it doesn't poll then. */
  active?: boolean;
}) {
  const t = useTranslations("jobs.description");
  const [replacing, setReplacing] = useState(false);
  const description = useQuery({
    queryKey: keys.description(job.id),
    queryFn: () => getDescription(job.id),
    refetchInterval: (query) => {
      const data = query.state.data;
      return active && data && !DESCRIPTION_FINAL.has(data.status) ? pollMs : false;
    },
  });

  if (description.isPending) return <Skeleton className="h-40 w-full" />;
  // A failed load is not "no description": the upload form would invite replacing one.
  if (description.isError) return <QueryFailed onRetry={() => void description.refetch()} />;
  const current = description.data ?? null;
  if (current === null || replacing) {
    return canEdit ? (
      <SubmitPanel
        jobId={job.id}
        onSent={() => setReplacing(false)}
        onCancel={current === null ? undefined : () => setReplacing(false)}
      />
    ) : (
      <p className="text-muted-foreground text-sm">{t("none")}</p>
    );
  }

  const waiting =
    current.status === "parsed" && current.extraction !== null && job.jd_document_id !== current.id;
  const described =
    job.jd_document_id !== null || job.description.trim() !== "" || job.skills.length > 0;
  return (
    <div className="grid max-w-4xl gap-6">
      {current.status === "parsed" ? null : <Progress document={current} canEdit={canEdit} />}
      {waiting && canEdit ? <ReviewForm job={job} document={current} /> : null}
      {described ? <JobView job={job} /> : null}
      {described ? <PostingCard jobId={job.id} jobStatus={job.status} canEdit={canEdit} /> : null}
      {described ? <CriteriaPanel jobId={job.id} canEdit={canEdit} /> : null}
      {described ? <ScoringPanel jobId={job.id} canEdit={canEdit} /> : null}
      <OriginalFile document={current} onReplace={canEdit ? () => setReplacing(true) : undefined} />
    </div>
  );
}

/** The job as its description has it. */
function JobView({ job }: { job: Job }) {
  const t = useTranslations("jobs.description.view");
  const labels = useTranslations("jobs");
  const format = useFormatter();
  const years = (value: number) => format.number(value, { maximumFractionDigits: 1 });
  const experience =
    job.experience_min !== null && job.experience_max !== null
      ? t("experienceRange", { min: years(job.experience_min), max: years(job.experience_max) })
      : job.experience_min !== null
        ? t("experienceFrom", { min: years(job.experience_min) })
        : job.experience_max !== null
          ? t("experienceUpTo", { max: years(job.experience_max) })
          : null;
  const facts: [string, string | null][] = [
    [t("location"), job.location],
    [t("workModel"), job.work_model ? labels(`workModels.${job.work_model}`) : null],
    [t("experience"), experience],
    [t("employmentType"), labels(`employmentTypes.${job.employment_type}`)],
  ];
  const sectioned = job.responsibilities.length > 0 || job.qualifications.length > 0;
  const list = (title: string, items: readonly string[]) =>
    items.length > 0 ? (
      <section className="grid gap-2">
        <h2 className="font-semibold text-[0.9375rem]">{title}</h2>
        <ul className="grid list-disc gap-1.5 pl-5 text-[0.9375rem] leading-relaxed marker:text-muted-foreground">
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </section>
    ) : null;

  return (
    <>
      <dl className="surface-card grid grid-cols-2 divide-separator sm:grid-cols-4 sm:divide-x">
        {facts.map(([term, value]) => (
          <div key={term} className="grid gap-0.5 px-5 py-3.5">
            <dt className="text-muted-foreground text-xs">{term}</dt>
            <dd className={value ? "font-medium text-sm" : "text-muted-foreground text-sm"}>
              {value ?? t("notSet")}
            </dd>
          </div>
        ))}
      </dl>
      <section className="grid gap-3">
        <h2 className="font-semibold text-[0.9375rem]">{t("skills")}</h2>
        {job.skills.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("noSkills")}</p>
        ) : (
          <div className="grid gap-3">
            {IMPORTANCES.map((importance) => {
              const skills = job.skills.filter((skill) => skill.importance === importance);
              if (skills.length === 0) return null;
              return (
                <div key={importance} className="grid gap-1.5 sm:grid-cols-[7rem_1fr]">
                  <h3 className="pt-1 text-muted-foreground text-xs">
                    {labels(`skills.importances.${importance}`)}
                  </h3>
                  <ul className="flex flex-wrap gap-1.5">
                    {skills.map((skill) => (
                      <li
                        key={skill.name}
                        className={
                          importance === "required"
                            ? "rounded-full bg-accent-subtle px-2.5 py-1 font-medium text-accent text-xs"
                            : importance === "preferred"
                              ? "rounded-full bg-surface-sunken px-2.5 py-1 font-medium text-xs"
                              : "rounded-full border border-separator px-2.5 py-1 text-muted-foreground text-xs"
                        }
                      >
                        {skill.name}
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        )}
      </section>
      {list(t("responsibilities"), job.responsibilities)}
      {list(t("qualifications"), job.qualifications)}
      {job.description.trim() ? (
        sectioned ? (
          // The text repeats the lists above, so it waits behind a disclosure.
          <details className="group surface-card px-5 py-3.5">
            <summary className="flex cursor-pointer list-none items-center gap-1.5 font-semibold text-[0.9375rem] [&::-webkit-details-marker]:hidden">
              <ChevronRight
                className="size-4 text-muted-foreground transition-transform duration-200 group-open:rotate-90 motion-reduce:transition-none"
                aria-hidden
              />
              {t("fullDescription")}
            </summary>
            <p className="mt-3 max-w-[72ch] whitespace-pre-line text-[0.9375rem] leading-relaxed">
              {job.description}
            </p>
          </details>
        ) : (
          <section className="grid gap-2">
            <h2 className="font-semibold text-[0.9375rem]">{t("description")}</h2>
            <p className="max-w-[72ch] whitespace-pre-line text-[0.9375rem] leading-relaxed">
              {job.description}
            </p>
          </section>
        )
      ) : null}
    </>
  );
}

/** The description as it was sent: the file (to download) or pasted text, and Replace. */
function OriginalFile({
  document,
  onReplace,
}: {
  document: JobDescription;
  onReplace?: (() => void) | undefined;
}) {
  const t = useTranslations("jobs.description.file");
  const format = useFormatter();
  const kind = document.filename?.includes(".")
    ? document.filename.split(".").pop()?.toUpperCase()
    : null;
  const size =
    document.size >= 1024 * 1024
      ? format.number(document.size / (1024 * 1024), {
          style: "unit",
          unit: "megabyte",
          maximumFractionDigits: 1,
        })
      : format.number(Math.max(1, Math.round(document.size / 1024)), {
          style: "unit",
          unit: "kilobyte",
        });
  const details = [
    kind,
    size,
    format.dateTime(new Date(document.created_at), { dateStyle: "medium" }),
  ].filter(Boolean);
  return (
    <section
      aria-label={t("label")}
      className="surface-card flex flex-wrap items-center gap-x-4 gap-y-3 px-5 py-4"
    >
      <span className="flex size-10 shrink-0 items-center justify-center rounded-[0.625rem] bg-surface-sunken text-muted-foreground">
        <FileText className="size-5" aria-hidden />
      </span>
      <div className="grid min-w-0 flex-1 gap-0.5">
        <span className="truncate font-medium text-sm">{document.filename ?? t("pasted")}</span>
        <span className="text-muted-foreground text-xs">{details.join(" · ")}</span>
      </div>
      <div className="flex gap-2">
        {document.filename ? (
          <Button asChild variant="secondary" size="sm">
            <a href={downloadHref(document.id)} download>
              <Download className="size-4" aria-hidden />
              {t("download")}
            </a>
          </Button>
        ) : null}
        {onReplace ? (
          <Button variant="secondary" size="sm" onClick={onReplace}>
            {t("replace")}
          </Button>
        ) : null}
      </div>
    </section>
  );
}

function Progress({ document, canEdit }: { document: JobDescription; canEdit: boolean }) {
  const t = useTranslations("jobs.description");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const retry = useMutation({
    mutationFn: () => retryDocument(document.id),
    onSuccess: () => {
      toast.success(t("retried"), {});
      void queryClient.invalidateQueries({ queryKey: ["jobs", "detail"] });
    },
    onError: problems.show,
  });

  if (document.status === "quarantined") {
    return (
      <p role="alert" className="rounded-lg bg-danger-subtle px-4 py-3 text-danger text-sm">
        {t("quarantined")}
      </p>
    );
  }
  if (document.status === "failed") {
    const code = (ERRORS as readonly string[]).includes(document.error_code ?? "")
      ? (document.error_code as (typeof ERRORS)[number])
      : "unknown";
    return (
      <div className="grid gap-3 rounded-lg bg-warning-subtle px-4 py-3">
        <p role="alert" className="text-sm text-warning">
          {t("failed", { reason: t(`errors.${code}`) })}
        </p>
        {canEdit ? (
          <Button className="w-fit" disabled={retry.isPending} onClick={() => retry.mutate()}>
            {t("retry")}
          </Button>
        ) : null}
      </div>
    );
  }
  return (
    <div role="status" className="surface-card flex items-center gap-3 px-5 py-4">
      <LoaderCircle className="size-5 shrink-0 animate-spin text-accent" aria-hidden />
      <div className="grid gap-0.5">
        <span className="font-medium text-sm">{t(`statuses.${document.status}`)}</span>
        <span className="text-muted-foreground text-xs">{t("working")}</span>
      </div>
    </div>
  );
}

/** Sends a description: a file dropped or chosen goes at once; pasted text on Read. */
function SubmitPanel({
  jobId,
  onSent,
  onCancel,
}: {
  jobId: string;
  onSent: () => void;
  /** Present when there is a description to go back to. */
  onCancel?: (() => void) | undefined;
}) {
  const t = useTranslations("jobs.description");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const key = useIdempotencyKey();
  const [mode, setMode] = useState<"upload" | "paste">("upload");
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  async function send(source: { file: File } | { text: string }) {
    setSending(true);
    try {
      await submitDescription(jobId, source, key.current());
      key.renew();
      toast.success(t("submitted"), {});
      await queryClient.invalidateQueries({ queryKey: keys.description(jobId) });
      void queryClient.invalidateQueries({ queryKey: keys.job(jobId) });
      onSent();
    } catch (failure) {
      problems.show(failure);
    } finally {
      setSending(false);
    }
  }

  function sendFile(files: File[]) {
    const file = files[0];
    if (!file) return;
    if (file.size > MAX_BYTES) {
      setError(t("tooLarge"));
      return;
    }
    setError(null);
    void send({ file });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!text.trim()) {
      setError(t("textRequired"));
      return;
    }
    setError(null);
    void send({ text: text.trim() });
  }

  const errorId = `${id}-error`;
  const message = error ? (
    <p id={errorId} role="alert" className="text-danger text-sm">
      {error}
    </p>
  ) : null;
  const cancel = onCancel ? (
    <Button type="button" variant="ghost" onClick={onCancel}>
      {t("keepCurrent")}
    </Button>
  ) : null;
  return (
    <div className="grid max-w-3xl gap-4">
      <p className="text-muted-foreground text-sm">{t("intro")}</p>
      <RadioGroup
        value={mode}
        aria-label={t("how")}
        onValueChange={(next) => {
          setMode(next as "upload" | "paste");
          setError(null);
        }}
        className="flex flex-wrap gap-4"
      >
        {(["upload", "paste"] as const).map((option) => (
          <div key={option} className="flex items-center gap-2">
            <RadioItem id={`${id}-${option}`} value={option} />
            <Label htmlFor={`${id}-${option}`} className="font-normal">
              {t(option)}
            </Label>
          </div>
        ))}
      </RadioGroup>
      {mode === "upload" ? (
        <>
          <FileDrop
            label={t("zone")}
            hint={t("hint")}
            accept={DESCRIPTION_ACCEPT}
            multiple={false}
            disabled={sending}
            onFiles={sendFile}
          />
          {message}
          {cancel ? <div>{cancel}</div> : null}
        </>
      ) : (
        <form method="post" noValidate onSubmit={submit} className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-text`}>{t("text")}</Label>
            <Textarea
              id={`${id}-text`}
              rows={12}
              value={text}
              aria-invalid={Boolean(error)}
              aria-describedby={error ? errorId : undefined}
              onChange={(event) => setText(event.target.value)}
            />
          </div>
          {message}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" className="w-fit" disabled={sending}>
              {t("submit")}
            </Button>
            {cancel}
          </div>
        </form>
      )}
    </div>
  );
}

function ReviewForm({ job, document }: { job: Job; document: JobDescription }) {
  const t = useTranslations("jobs.description.review");
  const form = useTranslations("jobs.form");
  const labels = useTranslations("jobs");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const found = document.extraction as unknown as Extraction;
  const extracted = [
    ...found.required_skills.map((skill) => ({ ...skill, importance: "required" as const })),
    ...found.preferred_skills.map((skill) => ({ ...skill, importance: "preferred" as const })),
  ];
  const lines = (items: { text: string }[], fallback: string[]) =>
    (items.length > 0 ? items.map((item) => item.text) : fallback).join("\n");

  const [title, setTitle] = useState(found.title ?? job.title);
  const [kept, setKept] = useState(() => new Set(extracted.map((skill) => skill.name)));
  // What the reviewer decided each skill is: as found, unless they change it.
  const [importance, setImportance] = useState<Record<string, "required" | "preferred">>(() =>
    Object.fromEntries(extracted.map((skill) => [skill.name, skill.importance])),
  );
  const [experienceMin, setExperienceMin] = useState(
    String(found.experience_min ?? job.experience_min ?? ""),
  );
  const [experienceMax, setExperienceMax] = useState(
    String(found.experience_max ?? job.experience_max ?? ""),
  );
  const [workModel, setWorkModel] = useState<string>(found.work_model ?? job.work_model ?? "");
  const [location, setLocation] = useState(found.location ?? job.location ?? "");
  const [responsibilities, setResponsibilities] = useState(
    lines(found.responsibilities, job.responsibilities),
  );
  const [qualifications, setQualifications] = useState(
    lines(found.qualifications, job.qualifications),
  );
  const [domain, setDomain] = useState(lines(found.domain, job.domain));

  const apply = useMutation({
    mutationFn: () => {
      const own: SkillValue[] = job.skills.map((skill) => ({
        name: skill.name,
        importance: skill.importance,
        min_years: skill.min_years,
      }));
      const taken = new Set(own.map((skill) => skill.name.toLowerCase()));
      const added: SkillValue[] = extracted
        .filter((skill) => kept.has(skill.name) && !taken.has(skill.name.toLowerCase()))
        .map((skill) => ({
          name: skill.name,
          importance: importance[skill.name] ?? skill.importance,
          min_years: null,
        }));
      const split = (text: string) =>
        text
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean);
      const amount = (text: string) => (text.trim() === "" ? null : Number(text));
      return applyDescription(job.id, {
        document_id: document.id,
        title: title.trim() || job.title,
        skills: [...own, ...added],
        experience_min: amount(experienceMin),
        experience_max: amount(experienceMax),
        work_model: (workModel || null) as WorkModel,
        location: location.trim() || null,
        responsibilities: split(responsibilities),
        qualifications: split(qualifications),
        domain: split(domain),
      });
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.job(job.id), saved);
      void queryClient.invalidateQueries({ queryKey: keys.list });
      toast.success(t("applied"), {});
    },
    onError: problems.show,
  });

  const field = (label: string, control: (id: string) => React.ReactNode, name: string) => (
    <div className="grid gap-1.5">
      <Label htmlFor={`${id}-${name}`}>{label}</Label>
      {control(`${id}-${name}`)}
    </div>
  );
  const textarea = (name: string, label: string, value: string, set: (v: string) => void) =>
    field(
      label,
      (control) => (
        <Textarea
          id={control}
          rows={4}
          value={value}
          aria-describedby={`${id}-lines`}
          onChange={(event) => set(event.target.value)}
        />
      ),
      name,
    );

  return (
    <form
      method="post"
      noValidate
      className="grid gap-4 surface-card p-5"
      onSubmit={(event) => {
        event.preventDefault();
        apply.mutate();
      }}
    >
      <div className="grid gap-1">
        <h3 className="font-semibold text-base">{t("title")}</h3>
        <p className="text-muted-foreground text-sm">{t("hint")}</p>
        {found.dropped > 0 ? (
          <p className="text-sm text-warning">{t("dropped", { count: found.dropped })}</p>
        ) : null}
        {found.truncated ? <p className="text-sm text-warning">{t("truncated")}</p> : null}
      </div>
      {field(
        form("title"),
        (control) => (
          <Input id={control} value={title} onChange={(event) => setTitle(event.target.value)} />
        ),
        "title",
      )}
      {(["required", "preferred"] as const).map((group) => {
        const skills = extracted.filter((skill) => skill.importance === group);
        if (skills.length === 0) return null;
        return (
          <fieldset key={group} className="grid gap-2">
            <legend className="mb-1 font-medium text-sm">
              {t(group === "required" ? "requiredSkills" : "preferredSkills")}
            </legend>
            <ul className="grid gap-2">
              {skills.map((skill, position) => {
                // (A skill's name may have spaces; an id may not.)
                const control = `${id}-skill-${group}-${position}`;
                return (
                  <li key={skill.name} className="flex items-start gap-2">
                    <Checkbox
                      id={control}
                      className="mt-0.5"
                      checked={kept.has(skill.name)}
                      aria-describedby={`${control}-quote`}
                      onCheckedChange={(checked) =>
                        setKept((previous) => {
                          const next = new Set(previous);
                          if (checked === true) next.add(skill.name);
                          else next.delete(skill.name);
                          return next;
                        })
                      }
                    />
                    <div className="grid gap-0.5">
                      <Label htmlFor={control} className="font-normal">
                        {skill.name}
                      </Label>
                      <span id={`${control}-quote`} className="text-muted-foreground text-xs">
                        {t("quote", { quote: skill.quote })}
                      </span>
                    </div>
                    <NativeSelect
                      aria-label={t("treatAs", { name: skill.name })}
                      className="ml-auto w-32"
                      value={importance[skill.name] ?? skill.importance}
                      onChange={(event) =>
                        setImportance((previous) => ({
                          ...previous,
                          [skill.name]: event.target.value as "required" | "preferred",
                        }))
                      }
                      options={[
                        { value: "required", label: t("required") },
                        { value: "preferred", label: t("preferred") },
                      ]}
                    />
                  </li>
                );
              })}
            </ul>
          </fieldset>
        );
      })}
      <div className="grid gap-4 sm:grid-cols-2">
        {field(
          form("experienceMin"),
          (control) => (
            <Input
              id={control}
              type="number"
              min={0}
              max={60}
              value={experienceMin}
              onChange={(event) => setExperienceMin(event.target.value)}
            />
          ),
          "experience-min",
        )}
        {field(
          form("experienceMax"),
          (control) => (
            <Input
              id={control}
              type="number"
              min={0}
              max={60}
              value={experienceMax}
              onChange={(event) => setExperienceMax(event.target.value)}
            />
          ),
          "experience-max",
        )}
        {field(
          form("workModel"),
          (control) => (
            <NativeSelect
              id={control}
              value={workModel}
              onChange={(event) => setWorkModel(event.target.value)}
              options={[
                { value: "", label: form("none") },
                ...WORK_MODELS.map((model) => ({
                  value: model,
                  label: labels(`workModels.${model}`),
                })),
              ]}
            />
          ),
          "work-model",
        )}
        {field(
          form("location"),
          (control) => (
            <Input
              id={control}
              value={location}
              onChange={(event) => setLocation(event.target.value)}
            />
          ),
          "location",
        )}
      </div>
      {textarea(
        "responsibilities",
        form("responsibilities"),
        responsibilities,
        setResponsibilities,
      )}
      {textarea("qualifications", form("qualifications"), qualifications, setQualifications)}
      {textarea("domain", form("domain"), domain, setDomain)}
      <p id={`${id}-lines`} className="text-muted-foreground text-xs">
        {form("oneByLine")}
      </p>
      <Button type="submit" className="w-fit" disabled={apply.isPending}>
        {t("apply")}
      </Button>
    </form>
  );
}
