"use client";

import { Button, Input, Label, NativeSelect, Sheet, SheetContent, toast } from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { type Job, type JobFields, updateJob } from "./api";
import { keys } from "./queries";
import { SkillPicker, type SkillValue } from "./skill-picker";

const WORK_MODELS = ["onsite", "hybrid", "remote"] as const;
const EMPLOYMENT_TYPES = ["full_time", "part_time", "contract", "internship", "temporary"] as const;

type Draft = {
  title: string;
  location: string;
  work_model: string;
  employment_type: Job["employment_type"];
  experience_min: string;
  experience_max: string;
  skills: SkillValue[];
};

function draftOf(job: Job): Draft {
  return {
    title: job.title,
    location: job.location ?? "",
    work_model: job.work_model ?? "",
    employment_type: job.employment_type,
    experience_min: job.experience_min === null ? "" : String(job.experience_min),
    experience_max: job.experience_max === null ? "" : String(job.experience_max),
    skills: job.skills.map((skill) => ({
      name: skill.name,
      importance: skill.importance,
      min_years: skill.min_years,
    })),
  };
}

const years = (text: string) => (text.trim() === "" ? null : Number(text));

/** What the draft changes, as a PATCH body: only the fields that differ are sent. */
export function changesOf(job: Job, draft: Draft): JobFields {
  const before = draftOf(job);
  const changes: JobFields = {};
  if (draft.title.trim() !== before.title) changes.title = draft.title.trim();
  if (draft.location.trim() !== before.location) changes.location = draft.location.trim() || null;
  if (draft.work_model !== before.work_model) {
    changes.work_model = (draft.work_model || null) as Exclude<JobFields["work_model"], undefined>;
  }
  if (draft.employment_type !== before.employment_type) {
    changes.employment_type = draft.employment_type;
  }
  if (draft.experience_min !== before.experience_min) {
    changes.experience_min = years(draft.experience_min);
  }
  if (draft.experience_max !== before.experience_max) {
    changes.experience_max = years(draft.experience_max);
  }
  if (JSON.stringify(draft.skills) !== JSON.stringify(before.skills)) changes.skills = draft.skills;
  return changes;
}

/** Edit details (C8-24): the job's title, where and how it's worked, the experience it asks
 * for and its skills with their importance. The description itself is on its own tab. */
export function EditSheet({
  job,
  open,
  onOpenChange,
}: {
  job: Job;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("jobs.edit");
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        title={t("title")}
        description={job.reference}
        closeLabel={t("close")}
        className="w-[min(34rem,100vw)]"
      >
        {/* Mounted afresh each time it opens, so it starts from the job as it is now. */}
        {open ? <EditForm job={job} onDone={() => onOpenChange(false)} /> : null}
      </SheetContent>
    </Sheet>
  );
}

function EditForm({ job, onDone }: { job: Job; onDone: () => void }) {
  const t = useTranslations("jobs.edit");
  const form = useTranslations("jobs.form");
  const labels = useTranslations("jobs");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [draft, setDraft] = useState(() => draftOf(job));
  const [error, setError] = useState<{ field: string; message: string } | null>(null);
  const set = (changes: Partial<Draft>) => setDraft((previous) => ({ ...previous, ...changes }));

  const save = useMutation({
    mutationFn: (changes: JobFields) => updateJob(job.id, changes),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.job(job.id), saved);
      void queryClient.invalidateQueries({ queryKey: keys.list });
      toast.success(t("saved"), {});
      onDone();
    },
    onError: problems.show,
  });

  function problem(): { field: string; message: string } | null {
    if (!draft.title.trim()) return { field: "title", message: form("titleRequired") };
    for (const field of ["experience_min", "experience_max"] as const) {
      const value = years(draft[field]);
      if (value !== null && !(value >= 0 && value <= 60)) {
        return { field, message: form("invalidNumber") };
      }
    }
    const low = years(draft.experience_min);
    const high = years(draft.experience_max);
    if (low !== null && high !== null && high < low) {
      return { field: "experience_max", message: form("rangeOrder") };
    }
    return null;
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = problem();
    setError(found);
    if (found) return;
    const changes = changesOf(job, draft);
    if (Object.keys(changes).length === 0) onDone();
    else save.mutate(changes);
  }

  const errorFor = (field: string) =>
    error?.field === field
      ? { "aria-invalid": true as const, "aria-describedby": `${id}-error` }
      : {};
  const message = (field: string) =>
    error?.field === field ? (
      <p id={`${id}-error`} role="alert" className="text-danger text-xs">
        {error.message}
      </p>
    ) : null;

  return (
    <form method="post" noValidate onSubmit={submit} className="grid gap-5">
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-title`}>{form("title")}</Label>
        <Input
          id={`${id}-title`}
          value={draft.title}
          maxLength={200}
          onChange={(event) => set({ title: event.target.value })}
          {...errorFor("title")}
        />
        {message("title")}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-location`}>{form("location")}</Label>
          <Input
            id={`${id}-location`}
            value={draft.location}
            maxLength={200}
            onChange={(event) => set({ location: event.target.value })}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-work-model`}>{form("workModel")}</Label>
          <NativeSelect
            id={`${id}-work-model`}
            value={draft.work_model}
            onChange={(event) => set({ work_model: event.target.value })}
            options={[
              { value: "", label: form("none") },
              ...WORK_MODELS.map((model) => ({
                value: model,
                label: labels(`workModels.${model}`),
              })),
            ]}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-employment`}>{form("employmentType")}</Label>
          <NativeSelect
            id={`${id}-employment`}
            value={draft.employment_type}
            onChange={(event) =>
              set({ employment_type: event.target.value as Draft["employment_type"] })
            }
            options={EMPLOYMENT_TYPES.map((type) => ({
              value: type,
              label: labels(`employmentTypes.${type}`),
            }))}
          />
        </div>
        <fieldset className="grid gap-1.5">
          <legend className="mb-1.5 font-medium text-sm">{t("experience")}</legend>
          <div className="flex items-center gap-2">
            <Input
              type="number"
              min={0}
              max={60}
              aria-label={form("experienceMin")}
              value={draft.experience_min}
              onChange={(event) => set({ experience_min: event.target.value })}
              {...errorFor("experience_min")}
            />
            <span className="text-muted-foreground text-sm" aria-hidden>
              {t("to")}
            </span>
            <Input
              type="number"
              min={0}
              max={60}
              aria-label={form("experienceMax")}
              value={draft.experience_max}
              onChange={(event) => set({ experience_max: event.target.value })}
              {...errorFor("experience_max")}
            />
          </div>
          {message("experience_min")}
          {message("experience_max")}
        </fieldset>
      </div>
      <SkillPicker value={draft.skills} onChange={(skills) => set({ skills })} />
      <div className="flex justify-end gap-2 border-separator border-t pt-4">
        <Button type="button" variant="ghost" onClick={onDone}>
          {form("cancel")}
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {form("save")}
        </Button>
      </div>
    </form>
  );
}
