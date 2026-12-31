"use client";

import { Label, NativeSelect } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId } from "react";
import { activeRecruiters, type Me, recruiterKeys } from "./api";

export interface NewOwner {
  id: string;
  name: string;
}

/**
 * Who takes over a recruiter's jobs, or a single one: the admin themselves or another active recruiter, each
 * with the open jobs they already have, so the work doesn't pile up on one person. `none` is
 * what choosing nobody means here, and `hint` what a choice brings with it.
 */
export function NewOwnerSelect({
  label,
  none,
  from,
  me,
  value,
  onChange,
  hint,
}: {
  label: string;
  none: string;
  /** Whose they are now, who isn't offered again; no id when a job has no recruiter. */
  from: { id: string | null };
  me: Me;
  value: NewOwner | null;
  onChange: (owner: NewOwner | null) => void;
  hint?: string | undefined;
}) {
  const t = useTranslations("recruiters.reassign");
  const id = useId();
  const active = useQuery({ queryKey: recruiterKeys.active, queryFn: activeRecruiters });
  const others = (active.data ?? []).filter(
    (person) => person.id !== from.id && person.id !== me.id,
  );
  const people: NewOwner[] = from.id === me.id ? others : [me, ...others];

  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <NativeSelect
        id={id}
        value={value?.id ?? ""}
        aria-describedby={
          [hint ? `${id}-hint` : "", active.isError ? `${id}-error` : ""]
            .filter(Boolean)
            .join(" ") || undefined
        }
        onChange={(event) =>
          onChange(people.find((person) => person.id === event.target.value) ?? null)
        }
        options={[
          { value: "", label: none },
          ...(from.id === me.id ? [] : [{ value: me.id, label: t("you", { name: me.name }) }]),
          ...others.map((person) => ({
            value: person.id,
            label: t("person", { name: person.name, open: person.open_jobs }),
          })),
        ]}
      />
      {hint ? (
        <p id={`${id}-hint`} className="text-muted-foreground text-xs">
          {hint}
        </p>
      ) : null}
      {active.isError ? (
        <p id={`${id}-error`} role="alert" className="text-danger text-sm">
          {t("peopleFailed")}{" "}
          <button
            type="button"
            className="font-medium underline underline-offset-2"
            onClick={() => void active.refetch()}
          >
            {t("retry")}
          </button>
        </p>
      ) : null}
    </div>
  );
}
