"use client";

import { isApiProblem } from "@hirevion/api-client";
import {
  Badge,
  Button,
  cn,
  EmptyState,
  IconButton,
  Label,
  Skeleton,
  Switch,
  toast,
} from "@hirevion/ui";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowRight,
  ChevronLeft,
  Download,
  Link2,
  Printer,
  SearchX,
  X,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { type ReactNode, useId, useState } from "react";
import { saveBlob } from "@/admin/audit/api";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import { evaluationHref } from "@/evaluation/api";
import { CATEGORY_TONES, ELIGIBILITY_TONES } from "@/screening/evaluation-sheet";
import {
  COMPARE_FEWEST,
  type Compared,
  type ComparedCoding,
  type ComparedIntegrity,
  type ComparedScore,
  type Comparison,
  comparisonHref,
  comparisonKeys,
  exportComparison,
  getComparison,
} from "./api";
import { chosenIn, differs, linedUp, moved } from "./model";

/**
 * Two to four candidates of a job side by side (audit Q84). The candidates, their order and
 * whether their names show are in the address, so a link shows a colleague the same page, with
 * what that colleague may see. Rows line up; nothing is added up and nobody is put first.
 */
export function ComparisonPage({ jobId }: { jobId: string }) {
  const t = useTranslations("comparison");
  const search = useSearchParams();
  const router = useRouter();
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const markId = useId();
  const namesId = useId();
  const [mark, setMark] = useState(true);
  const chosen = chosenIn(search);
  const names = search.get("names") !== "hidden";
  const enough = chosen.length >= COMPARE_FEWEST;
  const found = useQuery({
    queryKey: comparisonKeys.of(jobId, chosen),
    queryFn: () => getComparison(jobId, chosen),
    enabled: enough,
    placeholderData: keepPreviousData,
  });
  const go = (ids: readonly string[], options: { names?: boolean } = { names }) =>
    router.replace(comparisonHref(jobId, ids, options), { scroll: false });
  const download = useMutation({
    mutationFn: () => withStepUp(() => exportComparison(jobId, chosen, names)),
    onSuccess: (file) =>
      saveBlob(file, `${found.data?.job.reference ?? "candidates"}-comparison.csv`),
    onError: problems.show,
  });
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(window.location.href);
      toast.success(t("linkCopied"), { description: t("linkCopiedHint") });
    } catch {
      toast.error(t("linkFailed"), {});
    }
  }

  const back = (
    <Link
      href={`/jobs/${jobId}?tab=ranking`}
      data-print="hide"
      className="-ml-1 flex w-fit items-center gap-0.5 text-accent text-sm hover:underline"
    >
      <ChevronLeft className="size-4" aria-hidden />
      {t("back")}
    </Link>
  );
  if (!enough || found.isError) {
    const missing = isApiProblem(found.error) && found.error.status === 404;
    return (
      <div className="grid gap-6">
        {back}
        <h1 className="font-semibold text-[1.875rem] leading-tight tracking-tight">{t("title")}</h1>
        <EmptyState
          icon={<SearchX />}
          title={t(!enough ? "choose" : missing ? "notFound" : "loadFailed")}
          description={t(!enough ? "chooseHint" : missing ? "notFoundHint" : "loadFailedHint")}
          {...(enough && !missing
            ? {
                action: (
                  <Button variant="secondary" onClick={() => void found.refetch()}>
                    {t("again")}
                  </Button>
                ),
              }
            : {})}
        />
      </div>
    );
  }
  return (
    <div className="grid gap-6">
      <div className="grid gap-3">
        {back}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="grid min-w-0 gap-1.5">
            <h1 className="text-balance font-semibold text-[1.875rem] leading-tight tracking-tight">
              {t("title")}
            </h1>
            {found.data ? (
              <p className="text-muted-foreground text-sm">
                {t("forJob", { job: found.data.job.title, reference: found.data.job.reference })}
              </p>
            ) : null}
          </div>
          <div className="flex flex-wrap gap-2" data-print="hide">
            <Button variant="secondary" onClick={() => void copyLink()}>
              <Link2 className="size-4" aria-hidden />
              {t("copyLink")}
            </Button>
            <Button variant="secondary" onClick={() => window.print()}>
              <Printer className="size-4" aria-hidden />
              {t("print")}
            </Button>
            {found.data?.can_export ? (
              <Button
                variant="secondary"
                disabled={download.isPending}
                onClick={() => download.mutate()}
              >
                <Download className="size-4" aria-hidden />
                {t("export")}
              </Button>
            ) : null}
          </div>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3" data-print="hide">
        <div className="flex items-center gap-2">
          <Switch id={markId} checked={mark} onCheckedChange={setMark} />
          <Label htmlFor={markId}>{t("markDifferences")}</Label>
        </div>
        <div className="flex items-center gap-2">
          <Switch
            id={namesId}
            checked={!names}
            onCheckedChange={(hide) => go(chosen, { names: !hide })}
            aria-describedby={`${namesId}-hint`}
          />
          <Label htmlFor={namesId}>{t("hideNames")}</Label>
          <span id={`${namesId}-hint`} className="text-muted-foreground text-xs">
            {t("hideNamesHint")}
          </span>
        </div>
      </div>
      {found.data ? (
        <ComparisonTable
          data={found.data}
          jobId={jobId}
          names={names}
          mark={mark}
          onMove={(at, by) => go(moved(chosen, at, by))}
          onRemove={(id) => go(chosen.filter((one) => one !== id))}
        />
      ) : (
        <Skeleton className="h-96 w-full rounded-2xl" />
      )}
    </div>
  );
}

interface Row {
  id: string;
  label: string;
  /** What each candidate's cell says, to tell whether they differ; null for free text. */
  values: string[] | null;
  cells: ReactNode[];
}
interface Part {
  id: string;
  title: string;
  hint?: string;
  rows: Row[];
}

export function ComparisonTable({
  data,
  jobId,
  names,
  mark,
  onMove,
  onRemove,
}: {
  data: Comparison;
  jobId: string;
  names: boolean;
  mark: boolean;
  onMove: (at: number, by: -1 | 1) => void;
  onRemove: (applicationId: string) => void;
}) {
  const t = useTranslations("comparison");
  const format = useFormatter();
  const parts = useParts(data, jobId);
  const people = data.candidates;
  const nameOf = (person: Compared, at: number) =>
    names ? person.name : t("candidate", { number: at + 1 });
  return (
    <div className="surface-card overflow-x-auto print:border-0 print:shadow-none">
      <table className="w-full border-collapse text-left align-top text-sm max-md:block md:table-fixed">
        <caption className="sr-only">{t("caption")}</caption>
        <colgroup>
          <col className="md:w-44 lg:w-52" />
        </colgroup>
        <thead className="max-md:block">
          <tr className="border-separator border-b max-md:grid max-md:gap-3 max-md:p-4">
            <th scope="col" className="p-4 font-medium text-muted-foreground max-md:sr-only">
              {t("compared")}
            </th>
            {people.map((person, at) => {
              const name = nameOf(person, at);
              return (
                <th
                  key={person.application_id}
                  scope="col"
                  className="p-4 align-top font-normal max-md:p-0"
                >
                  <div className="grid gap-1">
                    <Link
                      href={`/jobs/${jobId}?tab=ranking&candidate=${person.application_id}`}
                      className="w-fit break-words font-semibold text-[1.0625rem] hover:underline"
                    >
                      {name}
                    </Link>
                    <span className="text-muted-foreground text-xs">
                      {t("applied", {
                        date: format.dateTime(new Date(person.applied_at), { dateStyle: "medium" }),
                      })}
                    </span>
                    <span className="-ml-2 flex" data-print="hide">
                      <IconButton
                        icon={<ArrowLeft className="size-4" aria-hidden />}
                        label={t("moveLeft", { name })}
                        disabled={at === 0}
                        onClick={() => onMove(at, -1)}
                      />
                      <IconButton
                        icon={<ArrowRight className="size-4" aria-hidden />}
                        label={t("moveRight", { name })}
                        disabled={at === people.length - 1}
                        onClick={() => onMove(at, 1)}
                      />
                      {people.length > COMPARE_FEWEST ? (
                        <IconButton
                          icon={<X className="size-4" aria-hidden />}
                          label={t("remove", { name })}
                          onClick={() => onRemove(person.application_id)}
                        />
                      ) : null}
                    </span>
                  </div>
                </th>
              );
            })}
          </tr>
        </thead>
        {parts.map((part) => (
          <tbody key={part.id} className="max-md:block print:break-inside-avoid">
            <tr className="max-md:block">
              <th
                scope="rowgroup"
                colSpan={people.length + 1}
                className="bg-surface-muted px-4 py-2.5 text-left max-md:block"
              >
                <span className="font-semibold">{part.title}</span>
                {part.hint ? (
                  <span className="block font-normal text-muted-foreground text-xs">
                    {part.hint}
                  </span>
                ) : null}
              </th>
            </tr>
            {part.rows.map((row) => {
              const different = mark && differs(row.values);
              return (
                <tr
                  key={row.id}
                  className="border-separator border-b last:border-b-0 max-md:block max-md:py-3"
                  data-different={different || undefined}
                >
                  <th
                    scope="row"
                    className="px-4 py-3 align-top font-medium max-md:block max-md:pt-0 max-md:pb-2"
                  >
                    <span className="break-words">{row.label}</span>
                    {different ? (
                      <span className="mt-1 block font-normal text-muted-foreground text-xs">
                        {t("different")}
                      </span>
                    ) : null}
                  </th>
                  {row.cells.map((cell, at) => {
                    const person = people[at];
                    return (
                      <td
                        key={person?.application_id ?? at}
                        className={cn(
                          "break-words px-4 py-3 align-top max-md:grid max-md:grid-cols-[7rem_1fr] max-md:gap-3 max-md:py-1.5",
                          different && "bg-accent-subtle/50 print:bg-transparent",
                        )}
                      >
                        <span className="text-muted-foreground text-xs md:hidden" aria-hidden>
                          {person ? nameOf(person, at) : null}
                        </span>
                        <div className="min-w-0">{cell}</div>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        ))}
      </table>
    </div>
  );
}

/** The rows of every part, lined up. */
function useParts(data: Comparison, jobId: string): Part[] {
  const t = useTranslations("comparison");
  const statuses = useTranslations("comparison.decisions");
  const format = useFormatter();
  const people = data.candidates;
  const none = <Quiet>{t("nothing")}</Quiet>;
  const percent = (value: number | null | undefined) =>
    value === null || value === undefined ? null : format.number(value, { style: "percent" });
  const row = (
    id: string,
    label: string,
    values: (string | null)[],
    cell: (person: Compared, value: string | null) => ReactNode = (_, value) => value ?? none,
  ): Row => ({
    id,
    label,
    values: values.map((value) => value ?? ""),
    cells: people.map((person, at) => cell(person, values[at] ?? null)),
  });
  const free = (id: string, label: string, cell: (person: Compared) => ReactNode): Row => ({
    id,
    label,
    values: null,
    cells: people.map(cell),
  });
  const scoreKey = (score: ComparedScore | undefined) =>
    score ? `${score.state} ${score.value ?? ""}` : "none";

  const standing: Part = {
    id: "standing",
    title: t("parts.standing"),
    rows: [
      row(
        "decision",
        t("rows.decision"),
        people.map((person) => statuses(person.decision)),
      ),
      row(
        "round",
        t("rows.round"),
        people.map((person) => person.round_name),
        (_, value) => value ?? <Quiet>{t("noRound")}</Quiet>,
      ),
    ],
  };

  const notScreened = <Quiet>{t("notScreened")}</Quiet>;
  const resume: Part = {
    id: "resume",
    title: t("parts.resume"),
    rows: [
      row(
        "resume-score",
        t("rows.resumeScore"),
        people.map((person) => (person.resume ? String(person.resume.score) : null)),
        (person) =>
          person.resume ? (
            <span className="flex flex-wrap items-center gap-2">
              <span className="font-semibold tabular-nums">{person.resume.score}</span>
              <Category value={person.resume.category} />
            </span>
          ) : (
            notScreened
          ),
      ),
      row(
        "resume-coverage",
        t("rows.resumeCoverage"),
        people.map((person) => percent(person.resume?.coverage)),
        (person, value) => value ?? (person.resume ? none : notScreened),
      ),
      row(
        "must-haves",
        t("rows.mustHaves"),
        people.map((person) => person.resume?.eligibility ?? null),
        (person) =>
          person.resume?.eligibility ? (
            <Badge tone={ELIGIBILITY_TONES[person.resume.eligibility]}>
              {t(`mustHaves.overall.${person.resume.eligibility}`)}
            </Badge>
          ) : person.resume ? (
            none
          ) : (
            notScreened
          ),
      ),
      ...linedUp(
        people.map((person) =>
          (person.resume?.must_haves ?? []).map(({ key, label }) => ({ key, label })),
        ),
      ).map(({ key, label }) => {
        const of = (person: Compared) => person.resume?.must_haves.find((item) => item.key === key);
        return row(
          `must-have-${key}`,
          label,
          people.map((person) => of(person)?.status ?? null),
          (person) => {
            const item = of(person);
            if (!item) return person.resume ? none : notScreened;
            return (
              <div className="grid gap-1">
                <span>
                  {t(`mustHaves.${item.status}`)}
                  {item.confirmed ? (
                    <span className="text-muted-foreground"> {t("mustHaves.confirmed")}</span>
                  ) : null}
                </span>
                {item.quote ? <Said>{item.quote}</Said> : null}
              </div>
            );
          },
        );
      }),
      ...linedUp(
        people.map((person) =>
          (person.resume?.skills ?? []).map((skill) => ({
            key: skill.name.toLowerCase(),
            label: skill.name,
          })),
        ),
      ).map(({ key, label }) => {
        const of = (person: Compared) =>
          person.resume?.skills.find((skill) => skill.name.toLowerCase() === key);
        return row(
          `resume-skill-${key}`,
          t("rows.resumeSkill", { skill: label }),
          people.map((person) => {
            const skill = of(person);
            return skill ? `${skill.status} ${skill.months ?? ""}` : null;
          }),
          (person) => {
            const skill = of(person);
            if (!skill) return person.resume ? none : notScreened;
            return (
              <div className="grid gap-1">
                <span>
                  {t.has(`shown.${skill.status}` as "shown.match")
                    ? t(`shown.${skill.status}` as "shown.match")
                    : t("shown.unclear")}
                  {skill.months ? (
                    <span className="text-muted-foreground">
                      {" "}
                      {t("years", { years: Math.round((skill.months / 12) * 10) / 10 })}
                    </span>
                  ) : null}
                </span>
                {skill.quote ? <Said>{skill.quote}</Said> : null}
              </div>
            );
          },
        );
      }),
      free("resume-strengths", t("rows.resumeStrengths"), (person) =>
        person.resume ? <Lines items={person.resume.strengths} none={none} /> : notScreened,
      ),
      free("resume-concerns", t("rows.resumeConcerns"), (person) =>
        person.resume ? <Lines items={person.resume.concerns} none={none} /> : notScreened,
      ),
    ],
  };

  const noInterview = <Quiet>{t("noInterview")}</Quiet>;
  const link = (person: Compared, tab: string, at?: number | null) =>
    evaluationHref({
      job: jobId,
      interview: person.interview?.interview_id,
      tab,
      t: at ?? undefined,
    });
  const jump = (person: Compared, at: number | null | undefined) =>
    at === null || at === undefined || !person.interview?.recorded ? null : (
      <Link
        href={link(person, "conversation", at)}
        className="whitespace-nowrap text-accent text-xs hover:underline"
        data-print="hide"
      >
        {t("listen", { at: clock(at) })}
      </Link>
    );
  const findings = (person: Compared, which: "strengths" | "concerns") => {
    if (!person.interview) return noInterview;
    if (person.interview.overall.state === "hidden") return <Quiet>{t("states.hidden")}</Quiet>;
    const items = person.interview[which];
    if (items.length === 0) return none;
    return (
      <ul className="grid gap-2">
        {items.map((item) => (
          <li key={item.text}>
            {item.text} {jump(person, item.at_ms)}
          </li>
        ))}
      </ul>
    );
  };
  const interview: Part = {
    id: "interview",
    title: t("parts.interview"),
    hint: t("parts.interviewHint"),
    rows: [
      row(
        "interview-score",
        t("rows.interviewScore"),
        people.map((person) => scoreKey(person.interview?.overall)),
        (person) =>
          person.interview ? (
            <div className="grid gap-1">
              <Score score={person.interview.overall} />
              {person.interview.withheld_reason ? (
                <Quiet>
                  {t(`withheld.${person.interview.withheld_reason}` as "withheld.other")}
                </Quiet>
              ) : null}
              <Link
                href={link(person, "summary")}
                className="w-fit text-accent text-xs hover:underline"
                data-print="hide"
              >
                {t("openInterview", { reference: person.interview.reference })}
              </Link>
              {person.interviews > 1 ? (
                <Quiet>{t("latestOf", { count: person.interviews })}</Quiet>
              ) : null}
            </div>
          ) : (
            noInterview
          ),
      ),
      row(
        "interview-coverage",
        t("rows.interviewCoverage"),
        people.map((person) => percent(person.interview?.coverage)),
        (person, value) => value ?? (person.interview ? none : noInterview),
      ),
      ...linedUp(
        people.map((person) =>
          (person.interview?.skills ?? []).map((skill) => ({
            key: skill.name.toLowerCase(),
            label: skill.name,
          })),
        ),
      ).map(({ key, label }) => {
        const of = (person: Compared) =>
          person.interview?.skills.find((skill) => skill.name.toLowerCase() === key);
        return row(
          `interview-skill-${key}`,
          label,
          people.map((person) => scoreKey(of(person)?.score)),
          (person) => {
            const skill = of(person);
            if (!person.interview) return noInterview;
            if (!skill) {
              const state = person.interview.overall.state;
              return (
                <Quiet>
                  {t(
                    `states.${state === "hidden" || state === "waiting" || state === "not_held" ? state : "not_measured"}`,
                  )}
                </Quiet>
              );
            }
            return (
              <div className="grid gap-0.5">
                <Score score={skill.score} />
                <Quiet>
                  {t("asked", {
                    asked: skill.questions + skill.not_answered,
                    unanswered: skill.not_answered,
                  })}
                </Quiet>
              </div>
            );
          },
        );
      }),
      row(
        "communication",
        t("rows.communication"),
        people.map((person) => scoreKey(person.interview?.communication)),
        (person) =>
          person.interview ? <Score score={person.interview.communication} /> : noInterview,
      ),
      row(
        "coding",
        t("rows.coding"),
        people.map((person) =>
          person.interview
            ? `${person.interview.coding.state} ${person.interview.coding.points ?? ""}`
            : null,
        ),
        (person) => (person.interview ? <Coding coding={person.interview.coding} /> : noInterview),
      ),
      free("strengths", t("rows.strengths"), (person) => findings(person, "strengths")),
      free("concerns", t("rows.concerns"), (person) => findings(person, "concerns")),
      free("quotes", t("rows.quotes"), (person) =>
        person.interview?.quotes.length ? (
          <ul className="grid gap-3">
            {person.interview.quotes.map((quote) => (
              <li key={quote.text} className="grid gap-0.5">
                <Said>{quote.text}</Said>
                <span className="flex flex-wrap gap-x-2 text-muted-foreground text-xs">
                  {quote.about} {jump(person, quote.at_ms)}
                </span>
              </li>
            ))}
          </ul>
        ) : person.interview ? (
          person.interview.overall.state === "hidden" ? (
            <Quiet>{t("states.hidden")}</Quiet>
          ) : (
            none
          )
        ) : (
          noInterview
        ),
      ),
      ...(data.sees_integrity
        ? [
            free("integrity", t("rows.integrity"), (person) =>
              person.interview ? (
                person.interview.integrity ? (
                  <div className="grid gap-1">
                    <Integrity seen={person.interview.integrity} />
                    {person.interview.integrity.noted > 0 ? (
                      <Link
                        href={link(person, "proctoring")}
                        className="w-fit text-accent text-xs hover:underline"
                        data-print="hide"
                      >
                        {t("integrity.look")}
                      </Link>
                    ) : null}
                  </div>
                ) : (
                  <Quiet>{t("states.hidden")}</Quiet>
                )
              ) : (
                noInterview
              ),
            ),
          ]
        : []),
    ],
  };

  const hidden = <Quiet>{t("states.hidden")}</Quiet>;
  const views: Part = {
    id: "people",
    title: t("parts.people"),
    rows: [
      free("recommendations", t("rows.recommendations"), (person) =>
        person.people_hidden ? (
          hidden
        ) : person.people.length === 0 ? (
          none
        ) : (
          <ul className="grid gap-3">
            {person.people.map((view) => (
              <li key={`${view.author} ${view.at}`} className="grid gap-0.5">
                <span className="font-medium">
                  {t("recommends", {
                    name: view.author,
                    what: t(`recommendations.${view.recommendation}`),
                  })}
                </span>
                {Object.keys(view.ratings).length > 0 ? (
                  <Quiet>
                    {Object.entries(view.ratings)
                      .map(([what, value]) =>
                        t("rating", {
                          what: t.has(`ratings.${what}` as "ratings.technical")
                            ? t(`ratings.${what}` as "ratings.technical")
                            : what,
                          value,
                        }),
                      )
                      .join(", ")}
                  </Quiet>
                ) : null}
                <span>{view.reason}</span>
              </li>
            ))}
          </ul>
        ),
      ),
      free("notes", t("rows.notes"), (person) =>
        person.people_hidden ? (
          hidden
        ) : person.notes.length === 0 ? (
          none
        ) : (
          <ul className="grid gap-2">
            {person.notes.map((note) => (
              <li key={`${note.author} ${note.at}`}>
                {note.text} <Quiet>{note.author}</Quiet>
              </li>
            ))}
          </ul>
        ),
      ),
    ],
  };
  return [standing, resume, ...(data.sees_interviews ? [interview] : []), views];
}

/** A moment of the recording: 4:05. */
function clock(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

const Quiet = ({ children }: { children: ReactNode }) => (
  <span className="text-muted-foreground text-xs">{children}</span>
);

const Said = ({ children }: { children: ReactNode }) => (
  <q className="text-muted-foreground text-xs">{children}</q>
);

function Lines({ items, none }: { items: readonly string[]; none: ReactNode }) {
  if (items.length === 0) return none;
  return (
    <ul className="grid gap-1.5">
      {items.map((item) => (
        <li key={item}>{item}</li>
      ))}
    </ul>
  );
}

function Category({ value }: { value: string | null }) {
  const t = useTranslations("screening.ranking.categories");
  if (value === null || !(value in CATEGORY_TONES)) return null;
  const category = value as keyof typeof CATEGORY_TONES;
  return <Badge tone={CATEGORY_TONES[category]}>{t(category)}</Badge>;
}

/** A score out of ten, or why there is none: never a zero that wasn't given. */
function Score({ score }: { score: ComparedScore }) {
  const t = useTranslations("comparison");
  const format = useFormatter();
  if (score.state !== "scored" || score.value === null) {
    return <Quiet>{t(`states.${score.state === "scored" ? "not_measured" : score.state}`)}</Quiet>;
  }
  return (
    <span>
      <span className="font-semibold tabular-nums">
        {format.number(score.value, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
      </span>
      <Quiet> {t("ofTen")}</Quiet>
      {score.changed ? <Quiet> {t("changed")}</Quiet> : null}
    </span>
  );
}

function Coding({ coding }: { coding: ComparedCoding }) {
  const t = useTranslations("comparison.coding");
  const format = useFormatter();
  return (
    <div className="grid gap-0.5">
      {coding.points !== null && coding.state === "scored" ? (
        <span>
          <span className="font-semibold tabular-nums">
            {format.number(coding.points, { maximumFractionDigits: 0 })}
          </span>
          <Quiet> {t("ofHundred")}</Quiet>
        </span>
      ) : (
        <Quiet>{t(coding.state === "scored" ? "waiting" : coding.state)}</Quiet>
      )}
      {coding.worth_a_look > 0 ? <Quiet>{t("look", { count: coding.worth_a_look })}</Quiet> : null}
    </div>
  );
}

function Integrity({ seen }: { seen: ComparedIntegrity }) {
  const t = useTranslations("comparison.integrity");
  if (!seen.watched) return <Quiet>{t("off")}</Quiet>;
  if (seen.noted === 0) {
    return (
      <span>
        {t("nothing")}
        {seen.set_aside > 0 ? <Quiet> {t("aside", { count: seen.set_aside })}</Quiet> : null}
      </span>
    );
  }
  return (
    <div className="grid gap-0.5">
      <span>{t("noted", { count: seen.noted })}</span>
      <Quiet>{t("detail", { confirmed: seen.confirmed, open: seen.to_review })}</Quiet>
      <Quiet>{t("notProof")}</Quiet>
    </div>
  );
}
