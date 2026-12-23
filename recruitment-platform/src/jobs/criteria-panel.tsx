"use client";

import {
  Badge,
  Button,
  Checkbox,
  IconButton,
  Input,
  Label,
  NativeSelect,
  Sheet,
  SheetContent,
  Skeleton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import {
  type CriteriaBody,
  type CriteriaRequirement,
  type CriteriaSkill,
  getCriteria,
  type JobCriteria,
  saveCriteria,
} from "./api";
import { MustHavesNotice } from "./must-haves";
import { keys, useMustHaves } from "./queries";

const IMPORTANCES = ["required", "preferred", "optional"] as const;
const WEIGHTS = [1, 2, 3, 4, 5] as const;
const EVIDENCE = ["any", "project", "professional"] as const;
const KINDS = [
  "education",
  "certification",
  "experience",
  "location",
  "work_authorization",
  "language",
  "relocation",
  "custom",
] as const;
const ON_FAIL = ["not_eligible", "review", "flag"] as const;
const IF_ABSENT = ["review", "fail"] as const;
const SENIORITY = [
  "intern",
  "junior",
  "mid",
  "senior",
  "lead",
  "principal",
  "manager",
  "executive",
] as const;

type Seniority = NonNullable<JobCriteria["seniority"]>;
/** A requirement being edited, with a key of its own: its statement changes as it's typed. */
type Draft = CriteriaRequirement & { key: string };

let drafts = 0;
const draftKey = () => {
  drafts += 1;
  return `requirement-${drafts}`;
};

/**
 * What a job's candidates are matched on (C8-35, C8-40): its skills, each with whether it's a
 * gate, its weight and the least evidence that counts; its requirements beyond the skills, with
 * what happens when one isn't met; its seniority, industry and other titles. `canEdit` is
 * `jobs.create`, which edits them in a sheet; the API checks it again.
 */
export function CriteriaPanel({ jobId, canEdit }: { jobId: string; canEdit: boolean }) {
  const t = useTranslations("jobs.criteria");
  const labels = useTranslations("jobs");
  const format = useFormatter();
  const headingId = useId();
  const skillsId = useId();
  const requirementsId = useId();
  const [editing, setEditing] = useState(false);
  const criteria = useQuery({ queryKey: keys.criteria(jobId), queryFn: () => getCriteria(jobId) });
  const data = criteria.data;
  const mustHaves = useMustHaves(jobId);

  return (
    <section aria-labelledby={headingId} className="grid gap-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="grid gap-0.5">
          <h2 id={headingId} className="font-semibold text-[0.9375rem]">
            {t("title")}
          </h2>
          <p className="text-muted-foreground text-xs">{t("lead")}</p>
        </div>
        {canEdit && data ? (
          <Button size="sm" variant="secondary" onClick={() => setEditing(true)}>
            {t("edit")}
          </Button>
        ) : null}
      </div>
      {mustHaves.data ? <MustHavesNotice found={mustHaves.data} /> : null}
      {criteria.isPending ? (
        <Skeleton className="h-32 w-full" />
      ) : criteria.isError ? (
        <QueryFailed onRetry={() => void criteria.refetch()} />
      ) : data ? (
        <div className="surface-card divide-y divide-separator text-sm">
          <div className="grid gap-2 px-5 py-4">
            <h3 id={skillsId} className="text-muted-foreground text-xs">
              {t("skills")}
            </h3>
            {data.skills.length === 0 ? (
              <p className="text-muted-foreground">{t("noSkills")}</p>
            ) : (
              <ul aria-labelledby={skillsId} className="grid gap-2">
                {data.skills.map((skill) => (
                  <li key={skill.name} className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="font-medium">{skill.name}</span>
                    <span className="text-muted-foreground text-xs">
                      {labels(`skills.importances.${skill.importance}`)}
                    </span>
                    {skill.mandatory ? <Badge tone="accent">{t("gate")}</Badge> : null}
                    {skill.min_evidence === "any" ? null : (
                      <Badge tone="neutral">{t(`evidence.${skill.min_evidence}`)}</Badge>
                    )}
                    {skill.min_years ? (
                      <span className="text-xs tabular-nums">
                        {t("years", {
                          years: format.number(skill.min_years, { maximumFractionDigits: 1 }),
                        })}
                      </span>
                    ) : null}
                    {skill.weight > 1 ? (
                      <span className="text-muted-foreground text-xs">
                        {t("weight", { weight: skill.weight })}
                      </span>
                    ) : null}
                    {skill.alternatives.length > 0 ? (
                      <span className="text-muted-foreground text-xs">
                        {t("alternatives", { names: skill.alternatives.join(", ") })}
                      </span>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="grid gap-2 px-5 py-4">
            <h3 id={requirementsId} className="text-muted-foreground text-xs">
              {t("requirements")}
            </h3>
            {data.requirements.length === 0 ? (
              <p className="text-muted-foreground">{t("noRequirements")}</p>
            ) : (
              <ul aria-labelledby={requirementsId} className="grid gap-2.5">
                {data.requirements.map((requirement) => (
                  <li key={`${requirement.kind}-${requirement.statement}`} className="grid gap-0.5">
                    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="text-muted-foreground text-xs">
                        {t(`kinds.${requirement.kind}`)}
                      </span>
                      <span className="font-medium">{requirement.statement}</span>
                      {requirement.mandatory ? <Badge tone="accent">{t("gate")}</Badge> : null}
                    </span>
                    <span className="text-muted-foreground text-xs">
                      {requirement.mandatory
                        ? t("policies", {
                            onFail: t(`onFail.${requirement.on_fail}`),
                            ifAbsent: t(`ifAbsent.${requirement.if_absent}`),
                          })
                        : t("onFail.flag")}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <dl className="grid gap-x-6 gap-y-3 px-5 py-4 sm:grid-cols-3">
            {(
              [
                [t("seniority"), data.seniority ? t(`seniorityLevels.${data.seniority}`) : null],
                [t("industry"), data.industry],
                [
                  t("titles"),
                  data.alternative_titles.length > 0 ? data.alternative_titles.join(", ") : null,
                ],
              ] as const
            ).map(([term, value]) => (
              <div key={term} className="grid gap-0.5">
                <dt className="text-muted-foreground text-xs">{term}</dt>
                <dd className={value ? "font-medium" : "text-muted-foreground"}>
                  {value ?? t("notSet")}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}
      {editing && data ? (
        <CriteriaSheet jobId={jobId} criteria={data} onClose={() => setEditing(false)} />
      ) : null}
    </section>
  );
}

/** Edits the criteria; Save sends them all, and the job gets a new version. */
function CriteriaSheet({
  jobId,
  criteria,
  onClose,
}: {
  jobId: string;
  criteria: JobCriteria;
  onClose: () => void;
}) {
  const t = useTranslations("jobs.criteria");
  const labels = useTranslations("jobs");
  const form = useTranslations("jobs.form");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [skills, setSkills] = useState<CriteriaSkill[]>(criteria.skills);
  const [requirements, setRequirements] = useState<Draft[]>(() =>
    criteria.requirements.map((requirement) => ({ ...requirement, key: draftKey() })),
  );
  const [seniority, setSeniority] = useState<Seniority | "">(criteria.seniority ?? "");
  const [industry, setIndustry] = useState(criteria.industry ?? "");
  const [titles, setTitles] = useState(criteria.alternative_titles.join(", "));
  const [tried, setTried] = useState(false);
  const mustHaves = useMustHaves(jobId);
  // The gates as they stand in the sheet, before they're saved.
  const gates =
    skills.filter((skill) => skill.mandatory).length +
    requirements.filter((item) => item.mandatory && item.on_fail !== "flag").length;

  const save = useMutation({
    mutationFn: (body: CriteriaBody) => saveCriteria(jobId, body),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.criteria(jobId), saved);
      void queryClient.invalidateQueries({ queryKey: keys.job(jobId), exact: true });
      void queryClient.invalidateQueries({ queryKey: keys.mustHaves(jobId) });
      toast.success(t("sheet.saved"), {});
      onClose();
    },
    onError: problems.show,
  });

  const setSkill = (index: number, change: Partial<CriteriaSkill>) =>
    setSkills((previous) =>
      previous.map((skill, at) => (at === index ? { ...skill, ...change } : skill)),
    );
  const setRequirement = (key: string, change: Partial<Draft>) =>
    setRequirements((previous) =>
      previous.map((requirement) =>
        requirement.key === key ? { ...requirement, ...change } : requirement,
      ),
    );

  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    if (requirements.some((requirement) => !requirement.statement.trim())) return;
    save.mutate({
      skills: skills.map((skill) => ({
        name: skill.name,
        importance: skill.importance,
        min_years: skill.min_years,
        kind: skill.kind,
        weight: skill.weight,
        mandatory: skill.mandatory,
        min_evidence: skill.min_evidence,
        alternatives: skill.alternatives,
        quote: skill.quote,
        origin: skill.origin,
      })),
      requirements: requirements.map((requirement) => ({
        kind: requirement.kind,
        statement: requirement.statement.trim(),
        rule: requirement.rule,
        mandatory: requirement.mandatory,
        on_fail: requirement.on_fail,
        if_absent: requirement.if_absent,
        quote: requirement.quote,
        origin: requirement.origin,
      })),
      alternative_titles: titles
        .split(",")
        .map((title) => title.trim())
        .filter(Boolean),
      seniority: seniority === "" ? null : seniority,
      industry: industry.trim() || null,
    });
  }

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent
        title={t("sheet.title")}
        closeLabel={t("sheet.close")}
        className="w-[min(40rem,100vw)]"
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-6 text-sm">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-seniority`}>{t("seniority")}</Label>
              <NativeSelect
                id={`${id}-seniority`}
                value={seniority}
                onChange={(event) => setSeniority(event.target.value as Seniority | "")}
                options={[
                  { value: "", label: t("notSet") },
                  ...SENIORITY.map((level) => ({
                    value: level,
                    label: t(`seniorityLevels.${level}`),
                  })),
                ]}
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-industry`}>{t("industry")}</Label>
              <Input
                id={`${id}-industry`}
                value={industry}
                maxLength={200}
                onChange={(event) => setIndustry(event.target.value)}
              />
            </div>
            <div className="grid gap-1.5 sm:col-span-2">
              <Label htmlFor={`${id}-titles`}>{t("titles")}</Label>
              <Input
                id={`${id}-titles`}
                value={titles}
                aria-describedby={`${id}-titles-hint`}
                onChange={(event) => setTitles(event.target.value)}
              />
              <p id={`${id}-titles-hint`} className="text-muted-foreground text-xs">
                {t("sheet.titlesHint")}
              </p>
            </div>
          </div>

          <div aria-live="polite">
            {mustHaves.data && gates > mustHaves.data.limit ? (
              <MustHavesNotice found={mustHaves.data} count={gates} />
            ) : null}
          </div>

          <section aria-labelledby={`${id}-skills`} className="grid gap-2">
            <h3 id={`${id}-skills`} className="font-semibold text-[0.9375rem]">
              {t("skills")}
            </h3>
            {skills.length === 0 ? (
              <p className="text-muted-foreground">{t("noSkills")}</p>
            ) : (
              <ul className="surface-card divide-y divide-separator">
                {skills.map((skill, index) => (
                  <li key={skill.name} className="grid gap-2.5 px-4 py-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-medium">{skill.name}</span>
                      <span className="flex items-center gap-2">
                        <Checkbox
                          id={`${id}-gate-${index}`}
                          aria-label={t("sheet.gate", { name: skill.name })}
                          checked={skill.mandatory}
                          onCheckedChange={(checked) =>
                            setSkill(index, { mandatory: checked === true })
                          }
                        />
                        <label htmlFor={`${id}-gate-${index}`} className="text-xs">
                          {t("gate")}
                        </label>
                      </span>
                    </div>
                    <div className="grid gap-2 sm:grid-cols-3">
                      <NativeSelect
                        aria-label={t("sheet.importance", { name: skill.name })}
                        value={skill.importance}
                        onChange={(event) =>
                          setSkill(index, {
                            importance: event.target.value as CriteriaSkill["importance"],
                          })
                        }
                        options={IMPORTANCES.map((importance) => ({
                          value: importance,
                          label: labels(`skills.importances.${importance}`),
                        }))}
                      />
                      <NativeSelect
                        aria-label={t("sheet.weight", { name: skill.name })}
                        value={String(skill.weight)}
                        onChange={(event) =>
                          setSkill(index, { weight: Number(event.target.value) })
                        }
                        options={WEIGHTS.map((weight) => ({
                          value: String(weight),
                          label: t("weight", { weight }),
                        }))}
                      />
                      <NativeSelect
                        aria-label={t("sheet.evidence", { name: skill.name })}
                        value={skill.min_evidence}
                        onChange={(event) =>
                          setSkill(index, {
                            min_evidence: event.target.value as CriteriaSkill["min_evidence"],
                          })
                        }
                        options={EVIDENCE.map((level) => ({
                          value: level,
                          label: t(`evidence.${level}`),
                        }))}
                      />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section aria-labelledby={`${id}-requirements`} className="grid gap-2">
            <h3 id={`${id}-requirements`} className="font-semibold text-[0.9375rem]">
              {t("requirements")}
            </h3>
            {requirements.length === 0 ? (
              <p className="text-muted-foreground">{t("noRequirements")}</p>
            ) : null}
            {requirements.map((requirement) => {
              const name = requirement.statement.trim() || t("sheet.newRequirement");
              const missing = tried && !requirement.statement.trim();
              const field = `${id}-${requirement.key}`;
              return (
                <fieldset
                  key={requirement.key}
                  className="surface-card m-0 grid min-w-0 gap-3 border-0 px-4 py-3"
                >
                  <legend className="sr-only">{name}</legend>
                  <div className="grid gap-1.5">
                    <Label htmlFor={`${field}-statement`}>{t("sheet.statement")}</Label>
                    <Input
                      id={`${field}-statement`}
                      value={requirement.statement}
                      maxLength={300}
                      onChange={(event) =>
                        setRequirement(requirement.key, { statement: event.target.value })
                      }
                      {...(missing
                        ? { "aria-invalid": true, "aria-describedby": `${field}-error` }
                        : {})}
                    />
                    {missing ? (
                      <p id={`${field}-error`} role="alert" className="text-danger text-xs">
                        {t("sheet.statementRequired")}
                      </p>
                    ) : null}
                  </div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="grid gap-1.5">
                      <Label htmlFor={`${field}-kind`}>{t("sheet.kind")}</Label>
                      <NativeSelect
                        id={`${field}-kind`}
                        value={requirement.kind}
                        onChange={(event) =>
                          // A rule is typed by its kind, so a new kind starts without one.
                          setRequirement(requirement.key, {
                            kind: event.target.value as Draft["kind"],
                            rule: {},
                          })
                        }
                        options={KINDS.map((kind) => ({ value: kind, label: t(`kinds.${kind}`) }))}
                      />
                    </div>
                    <div className="grid gap-1.5">
                      <Label htmlFor={`${field}-on-fail`}>{t("sheet.onFail")}</Label>
                      <NativeSelect
                        id={`${field}-on-fail`}
                        value={requirement.on_fail}
                        onChange={(event) =>
                          setRequirement(requirement.key, {
                            on_fail: event.target.value as Draft["on_fail"],
                          })
                        }
                        options={ON_FAIL.map((policy) => ({
                          value: policy,
                          label: t(`onFail.${policy}`),
                        }))}
                      />
                    </div>
                    <div className="grid gap-1.5">
                      <Label htmlFor={`${field}-if-absent`}>{t("sheet.ifAbsent")}</Label>
                      <NativeSelect
                        id={`${field}-if-absent`}
                        value={requirement.if_absent}
                        onChange={(event) =>
                          setRequirement(requirement.key, {
                            if_absent: event.target.value as Draft["if_absent"],
                          })
                        }
                        options={IF_ABSENT.map((policy) => ({
                          value: policy,
                          label: t(`ifAbsent.${policy}`),
                        }))}
                      />
                    </div>
                  </div>
                  <div className="flex items-center justify-between gap-3">
                    <span className="flex items-center gap-2">
                      <Checkbox
                        id={`${field}-mandatory`}
                        checked={requirement.mandatory}
                        onCheckedChange={(checked) =>
                          setRequirement(requirement.key, { mandatory: checked === true })
                        }
                      />
                      <Label htmlFor={`${field}-mandatory`} className="font-normal">
                        {t("sheet.mandatory")}
                      </Label>
                    </span>
                    <IconButton
                      label={t("sheet.remove", { name })}
                      icon={<Trash2 />}
                      onClick={() =>
                        setRequirements((previous) =>
                          previous.filter((item) => item.key !== requirement.key),
                        )
                      }
                    />
                  </div>
                </fieldset>
              );
            })}
            <div>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={() =>
                  setRequirements((previous) => [
                    ...previous,
                    {
                      key: draftKey(),
                      kind: "custom",
                      statement: "",
                      rule: {},
                      mandatory: true,
                      on_fail: "not_eligible",
                      if_absent: "review",
                      quote: null,
                      origin: "recruiter",
                    },
                  ])
                }
              >
                <Plus className="size-4" aria-hidden />
                {t("sheet.add")}
              </Button>
            </div>
          </section>

          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {form("cancel")}
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {t("sheet.save")}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  );
}
