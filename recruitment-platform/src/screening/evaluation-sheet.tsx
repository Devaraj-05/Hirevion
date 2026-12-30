"use client";

import { isApiProblem } from "@hirevion/api-client";
import {
  Badge,
  type BadgeTone,
  Button,
  Label,
  Sheet,
  SheetContent,
  Skeleton,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, ChevronLeft, ChevronRight } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { OpenFile } from "@/candidates/open-file";
import {
  type Quoted,
  ResumeQuote,
  translated,
  useLanguageName,
} from "@/candidates/resume-language";
import { SentForms } from "@/careers/sent-forms";
import { QueryFailed } from "@/data/query-failed";
import { type EmailText, messageKeys } from "@/messages/api";
import { CandidateEmails } from "@/messages/candidate-emails";
import { DecisionDialog } from "@/messages/decision-dialog";
import { useEmailNote } from "@/messages/email-note";
import { useMessageProblem } from "@/messages/problems";
import { keys as roundKeys } from "@/rounds/api";
import { CandidateRounds } from "@/rounds/candidate-rounds";
import {
  type ApplicationAction,
  type ApplicationScreening,
  actOnApplications,
  addCandidateNote,
  clearRequirement,
  type EligibilityItem,
  getApplicationScreening,
  listCandidateNotes,
  type MatchCategory,
  type RankedApplication,
  type ScreeningResult,
  verifyRequirement,
} from "./api";
import { keys } from "./keys";

/** The v1 factors (PRD §17), for results scored before C8-39, in the order they're shown. */
const FACTORS = [
  "required_skills",
  "experience",
  "projects",
  "preferred_skills",
  "domain",
  "education",
  "location",
] as const;
/** The scoring categories (C8-39), in the order the score is explained. */
const CATEGORIES = [
  "must_have",
  "experience",
  "responsibilities",
  "projects",
  "education",
  "preferred",
] as const;
/** The history actions that have words of their own; any other is shown as the API sent it. */
const HISTORY_ACTIONS = [
  "screened",
  "ranked",
  "shortlist",
  "reject",
  "hold",
  "review",
  "assign_recruiter",
  "assign_hiring_manager",
  "interview_invited",
  "interview_cancelled",
  "interview_completed",
  "screening_failed",
] as const;
const FLAGS = ["contradiction", "unsupported", "inferred", "not-judged", "no-passages"] as const;
const JUDGED_KINDS = ["responsibility", "domain", "seniority"] as const;
const SUGGESTED: readonly MatchCategory[] = ["strong", "good"];

type Status = "match" | "partial" | "no_match" | "unknown";
type Level = "professional" | "internship" | "project" | "mentioned";
type Overall = "pass" | "needs_review" | "fail";

interface SkillRecord {
  key: string;
  name: string;
  importance: "required" | "preferred" | "optional";
  mandatory?: boolean;
  match: "direct" | "alternative" | "related" | "none";
  via: string | null;
  level: Level | null;
  months?: number;
  last_used?: string | null;
  status: Status;
  source?: "rules" | "llm";
  evidence?: Quoted[];
}

interface Judged {
  id: string;
  kind: string;
  text: string;
  status: Status;
  evidence?: Quoted[];
  reasoning?: string;
  flags?: string[];
}

interface ExperienceRecord {
  relevant_months?: number;
  total_months?: number;
  last_relevant?: string | null;
  months_since_relevant?: number | null;
  best_title_similarity?: number | null;
  seniority?: {
    job: string;
    candidate: string;
    from: "title" | "years";
    alignment: "aligned" | "below" | "above";
  } | null;
}

interface Matching {
  skills?: SkillRecord[];
  criteria?: Judged[];
  experience?: ExperienceRecord | null;
  model?: string;
  prompt_version?: string;
}

interface CategoryScore {
  score: number | null;
  weight: number;
  contribution: number;
  applicable: boolean;
}

export const CATEGORY_TONES: Record<MatchCategory, BadgeTone> = {
  strong: "success",
  good: "accent",
  partial: "neutral",
  limited: "neutral",
  review: "info",
};
export const ELIGIBILITY_TONES: Record<Overall, BadgeTone> = {
  pass: "success",
  needs_review: "warning",
  fail: "danger",
};
const STATUS_TONES: Record<Status, BadgeTone> = {
  match: "success",
  partial: "warning",
  no_match: "danger",
  unknown: "neutral",
};
const REQUIREMENT_TONES: Record<EligibilityItem["status"], BadgeTone> = {
  pass: "success",
  fail: "danger",
  needs_review: "warning",
  unknown: "neutral",
};

/** Each line once: one resume line can back several skills, and the AI can repeat itself. */
function unique(items: readonly string[]): string[] {
  return [...new Set(items)];
}

/** The first lines quoted, each once. */
function Quotes({
  evidence,
  language,
  limit = 2,
}: {
  evidence: readonly Quoted[] | undefined;
  language: string | null;
  limit?: number;
}) {
  const once = new Map<string, Quoted>();
  for (const item of evidence ?? []) {
    if (item.quote && !once.has(item.quote)) once.set(item.quote, item);
  }
  return [...once]
    .slice(0, limit)
    .map(([quote, item]) => <ResumeQuote key={quote} item={item} language={language} />);
}

/** The language of the resume a result was made from; null for one scored before it was kept. */
function languageOf(result: ScreeningResult): string | null {
  const code = result.versions?.language;
  return typeof code === "string" ? code : null;
}

/** "4 years 2 months", in the catalogue's words. */
function useDuration() {
  const t = useTranslations("screening.sheet");
  return (months: number) => {
    const years = Math.floor(Math.max(0, months) / 12);
    const rest = Math.max(0, months) % 12;
    const parts = years > 0 ? [t("years", { count: years })] : [];
    if (rest > 0 || years === 0) parts.push(t("months", { count: rest }));
    return parts.join(" ");
  };
}

/** "Dec 2024" for the month "2024-12", in the reader's language. */
function useMonth() {
  const format = useFormatter();
  return (label: string) => {
    const [year, number] = label.split("-").map(Number);
    return format.dateTime(new Date(Date.UTC(year ?? 1970, (number ?? 1) - 1, 1)), {
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    });
  };
}

/** A section of the sheet: a heading the section is named by, then its content. */
function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="grid gap-2.5">
      <h3 id={id} className="font-semibold text-[0.9375rem]">
        {title}
      </h3>
      {children}
    </section>
  );
}

/**
 * Why a candidate ranks where they do (C8-40): for a result scored since C8-39, the overall
 * match and how its score is made, the skills with where the resume shows them, relevant
 * experience, projects, requirements (which a recruiter can verify), the AI's checked evidence,
 * the decisions and the notes. A result scored before shows its v1 factors. `canManage` is
 * `candidates.manage`; the API checks it again.
 */
export function EvaluationSheet({
  jobId,
  applicationId,
  name,
  rank,
  canManage,
  canSchedule,
  walk,
  onSchedule,
  onClose,
}: {
  jobId: string;
  applicationId: string;
  name: string;
  rank: number | null;
  canManage: boolean;
  canSchedule: boolean;
  /** Where the candidate stands in the list the sheet was opened from, and stepping through it;
   * null at an end. */
  walk?: {
    position: number;
    total: number;
    onPrevious: (() => void) | null;
    onNext: (() => void) | null;
  };
  /** Schedules this candidate's interview; it's given their name. */
  onSchedule: (name: string) => void;
  onClose: () => void;
}) {
  const t = useTranslations("screening");
  const detail = useQuery({
    queryKey: keys.application(applicationId),
    queryFn: () => getApplicationScreening(applicationId),
  });
  const person = detail.data?.candidate.name ?? name;
  const place = detail.data?.rank ?? rank;
  const result = detail.data?.result;
  // The next candidate is read from the top, wherever the last one was left.
  const top = useRef<HTMLDivElement>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: another candidate is what moves it
  useEffect(() => {
    top.current?.scrollIntoView({ block: "start" });
  }, [applicationId]);
  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent
        className="w-[min(42rem,100vw)]"
        title={
          !person
            ? t("sheet.untitled")
            : place
              ? t("evidence.title", { name: person, rank: place })
              : t("evidence.titleUnranked", { name: person })
        }
        closeLabel={t("evidence.close")}
        footer={
          walk || canSchedule ? (
            <div className="flex w-full flex-wrap items-center gap-x-3 gap-y-2">
              {walk ? (
                <>
                  <div className="flex gap-2">
                    <Button
                      variant="secondary"
                      aria-keyshortcuts="K"
                      disabled={!walk.onPrevious}
                      onClick={walk.onPrevious ?? undefined}
                    >
                      <ChevronLeft className="size-4" aria-hidden />
                      {t("sheet.previous")}
                    </Button>
                    <Button
                      variant="secondary"
                      aria-keyshortcuts="J"
                      disabled={!walk.onNext}
                      onClick={walk.onNext ?? undefined}
                    >
                      {t("sheet.next")}
                      <ChevronRight className="size-4" aria-hidden />
                    </Button>
                  </div>
                  <p aria-live="polite" className="text-muted-foreground text-xs tabular-nums">
                    <span className="sr-only">{person} </span>
                    <span>
                      {t("sheet.position", { position: walk.position, total: walk.total })}
                    </span>
                  </p>
                </>
              ) : null}
              {canSchedule ? (
                <Button className="ml-auto" onClick={() => onSchedule(person)}>
                  <CalendarPlus className="size-4" aria-hidden />
                  {t("ranking.scheduleOne")}
                </Button>
              ) : null}
            </div>
          ) : undefined
        }
      >
        <div key={applicationId} ref={top}>
          {detail.data?.resume?.can_open ? (
            <p className="mb-5 text-sm">
              <OpenFile documentId={detail.data.resume.id}>{t("sheet.openResume")}</OpenFile>
            </p>
          ) : null}
          {detail.isPending ? (
            <Skeleton className="h-64 w-full" />
          ) : detail.isError ? (
            <QueryFailed onRetry={() => void detail.refetch()} />
          ) : !result || !detail.data ? (
            <div className="grid gap-4 text-sm">
              <p>{t("evidence.noResult")}</p>
              <CandidateRounds applicationId={applicationId} />
              <SentForms applicationId={applicationId} />
              <CandidateEmails applicationId={applicationId} canManage={canManage} />
              <History entries={detail.data?.history ?? []} />
            </div>
          ) : result.scoring_version === 2 ? (
            <Evaluation
              jobId={jobId}
              screening={detail.data}
              result={result}
              canManage={canManage}
            />
          ) : (
            <div className="grid gap-6">
              <CandidateRounds applicationId={applicationId} />
              <SentForms applicationId={applicationId} />
              <CandidateEmails applicationId={applicationId} canManage={canManage} />
              <Factors result={result} history={detail.data.history} />
            </div>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function Evaluation({
  jobId,
  screening,
  result,
  canManage,
}: {
  jobId: string;
  screening: ApplicationScreening;
  result: ScreeningResult;
  canManage: boolean;
}) {
  const t = useTranslations("screening");
  const matching = (result.criteria ?? {}) as Matching;
  const skills = matching.skills ?? [];
  const judged = matching.criteria ?? [];
  const projects = judged.find((item) => item.kind === "projects");
  const eligibility = result.eligibility;
  const language = languageOf(result);
  return (
    <div className="grid gap-6 text-sm">
      <Overall result={result} />
      <Section title={t("sheet.skills")}>
        <ul className="surface-card divide-y divide-separator">
          {skills.map((skill) => (
            <SkillRow key={skill.key} skill={skill} language={language} />
          ))}
        </ul>
      </Section>
      <Experience experience={matching.experience ?? null} />
      <Section title={t("sheet.projects")}>
        {projects ? (
          <JudgedRow item={projects} language={language} labelled={false} />
        ) : (
          <p className="text-muted-foreground">{t("sheet.noProjects")}</p>
        )}
      </Section>
      <Section title={t("sheet.requirements")}>
        {eligibility && eligibility.items.length > 0 ? (
          <ul className="surface-card divide-y divide-separator">
            {eligibility.items.map((item) => (
              <RequirementRow
                key={item.key}
                jobId={jobId}
                applicationId={screening.application_id}
                item={item}
                language={language}
                canManage={canManage}
              />
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">{t("sheet.noRequirements")}</p>
        )}
      </Section>
      <Section title={t("sheet.evidence")}>
        <p className="text-muted-foreground text-xs">{t("sheet.evidenceLead")}</p>
        {judged.some((item) => (JUDGED_KINDS as readonly string[]).includes(item.kind)) ? (
          <ul className="surface-card divide-y divide-separator">
            {judged
              .filter((item) => (JUDGED_KINDS as readonly string[]).includes(item.kind))
              .map((item) => (
                <li key={item.id} className="px-4 py-3">
                  <JudgedRow item={item} language={language} />
                </li>
              ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">{t("sheet.noEvidence")}</p>
        )}
        <p className="text-muted-foreground text-xs">
          {t("sheet.judgedBy", {
            model: result.model,
            prompt: result.prompt_version,
            version: result.scoring_version,
          })}
        </p>
        <SimilarityLine result={result} />
      </Section>
      <CandidateRounds applicationId={screening.application_id} />
      {canManage ? (
        <Decide
          jobId={jobId}
          applicationId={screening.application_id}
          name={screening.candidate.name}
        />
      ) : null}
      <SentForms applicationId={screening.application_id} />
      <CandidateEmails applicationId={screening.application_id} canManage={canManage} />
      <Notes candidateId={screening.candidate.id} />
      <History entries={screening.history} />
      {result.blind != null ? (
        <p className="text-muted-foreground text-xs">
          {result.blind ? t("evidence.blind") : t("evidence.notBlind")}
        </p>
      ) : null}
    </div>
  );
}

function Overall({ result }: { result: ScreeningResult }) {
  const t = useTranslations("screening");
  const format = useFormatter();
  const listId = useId();
  const categories = (result.categories ?? {}) as Record<string, CategoryScore>;
  // A category with nothing to judge gives its weight to the others (C8-39), so each judged
  // one can earn its share of the 100 points that are left.
  const judged = CATEGORIES.filter((name) => categories[name]?.applicable);
  const shared = judged.reduce((sum, name) => sum + (categories[name]?.weight ?? 0), 0);
  const reshared = judged.length < CATEGORIES.filter((name) => categories[name]).length;
  const overall = result.eligibility?.status ?? null;
  const category = result.match_category ?? null;
  const warned = (reason: string) =>
    (result.warnings ?? []).some((warning) => warning.reason === reason);
  const language = languageOf(result);
  const languageName = useLanguageName();
  return (
    <Section title={t("sheet.overall")}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-[1.25rem] tabular-nums">
          {t("sheet.matchScore", { score: result.score })}
        </span>
        {category ? (
          <Badge tone={CATEGORY_TONES[category]}>{t(`ranking.categories.${category}`)}</Badge>
        ) : null}
        {overall ? (
          <Badge tone={ELIGIBILITY_TONES[overall]}>
            {t(`ranking.eligibilityStatus.${overall}`)}
          </Badge>
        ) : null}
      </div>
      {overall === "pass" && category && SUGGESTED.includes(category) ? (
        <p className="text-xs">{t("sheet.suggested")}</p>
      ) : null}
      {warned("resume-unread") ? (
        <p role="note" className="rounded-lg bg-warning-subtle p-3 text-warning text-xs">
          {t("sheet.unread")}
        </p>
      ) : null}
      {translated(language) ? (
        <p className="text-xs">{t("sheet.translated", { language: languageName(language) })}</p>
      ) : null}
      {language && warned("language-untested") ? (
        <p role="note" className="rounded-lg bg-warning-subtle p-3 text-warning text-xs">
          {t("sheet.untested", { language: languageName(language) })}
        </p>
      ) : null}
      {result.evidence_coverage != null ? (
        <p className="text-muted-foreground text-xs">
          {t("sheet.coverage", { share: Math.round(result.evidence_coverage * 100) })}
        </p>
      ) : null}
      <h4 id={listId} className="sr-only">
        {t("sheet.scoreTitle")}
      </h4>
      <ul aria-labelledby={listId} className="surface-card divide-y divide-separator">
        {CATEGORIES.map((name) => {
          const item = categories[name];
          if (!item) return null;
          const available = shared > 0 ? (100 * item.weight) / shared : 0;
          const share = available > 0 ? (item.contribution / available) * 100 : 0;
          return (
            <li key={name} className="grid gap-1.5 px-4 py-2.5">
              <div className="flex items-baseline justify-between gap-3">
                <span className="font-medium">{t(`sheet.categories.${name}`)}</span>
                <span className="text-muted-foreground text-xs tabular-nums">
                  {item.applicable
                    ? t("sheet.points", {
                        points: format.number(item.contribution, { maximumFractionDigits: 1 }),
                        weight: format.number(available, { maximumFractionDigits: 1 }),
                      })
                    : t("sheet.notJudged")}
                </span>
              </div>
              {item.applicable ? (
                // The points are in the words above; the bar only shows them.
                <div aria-hidden className="h-1 overflow-hidden rounded-full bg-surface-muted">
                  <div
                    className="h-full rounded-full bg-accent"
                    style={{ width: `${Math.max(0, Math.min(100, share))}%` }}
                  />
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
      {reshared ? <p className="text-muted-foreground text-xs">{t("sheet.reshared")}</p> : null}
    </Section>
  );
}

/** How close the resume's words are to the job's. No part of the score: it only puts people with
 * the same score in order. While a new embedding model is taken up there is no figure. */
function SimilarityLine({ result }: { result: ScreeningResult }) {
  const t = useTranslations("screening");
  if (result.semantic_similarity == null && result.similarity_status !== "rebuilding") return null;
  return (
    <p className="text-muted-foreground text-xs">
      {result.semantic_similarity == null
        ? t("evidence.similarityRebuilding")
        : t("evidence.similarity", { value: result.semantic_similarity.toFixed(2) })}
    </p>
  );
}

function SkillRow({ skill, language }: { skill: SkillRecord; language: string | null }) {
  const t = useTranslations("screening.sheet");
  const duration = useDuration();
  const month = useMonth();
  const own = skill.match === "direct" || skill.match === "alternative";
  const where =
    skill.match === "related"
      ? t("match.related", { via: skill.via ?? "" })
      : skill.match === "none"
        ? t("match.none")
        : skill.match === "alternative"
          ? t("match.alternative", { via: skill.via ?? "" })
          : skill.level
            ? t(`level.${skill.level}`)
            : t("match.direct");
  return (
    <li className="grid gap-1 px-4 py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{skill.name}</span>
        <span className="text-muted-foreground text-xs">{t(`importance.${skill.importance}`)}</span>
        {skill.mandatory ? <Badge tone="neutral">{t("gate")}</Badge> : null}
        <Badge tone={STATUS_TONES[skill.status]} className="ml-auto">
          {t(`status.${skill.status}`)}
        </Badge>
      </div>
      <p className="text-xs">
        {where}
        {own && skill.match === "alternative" && skill.level
          ? ` · ${t(`level.${skill.level}`)}`
          : ""}
        {own && (skill.months ?? 0) >= 1
          ? ` · ${t("duration", { duration: duration(skill.months ?? 0) })}`
          : ""}
        {own && skill.last_used ? ` · ${t("lastUsed", { month: month(skill.last_used) })}` : ""}
      </p>
      {skill.source === "llm" ? <p className="text-muted-foreground text-xs">{t("byAi")}</p> : null}
      <Quotes evidence={skill.evidence} language={language} />
    </li>
  );
}

/** One judgement of the AI's; `labelled` says its kind (not under a heading that says it). */
function JudgedRow({
  item,
  language,
  labelled = true,
}: {
  item: Judged;
  language: string | null;
  labelled?: boolean;
}) {
  const t = useTranslations("screening.sheet");
  const kind = !labelled
    ? undefined
    : (["responsibility", "domain", "seniority", "projects"] as const).find(
        (name) => name === item.kind,
      );
  return (
    <div className="grid gap-1">
      <div className="flex flex-wrap items-center gap-2">
        {kind ? (
          <span className="text-muted-foreground text-xs">{t(`criterionKinds.${kind}`)}</span>
        ) : null}
        <span className="font-medium">{item.text}</span>
        <Badge tone={STATUS_TONES[item.status]} className="ml-auto">
          {t(`status.${item.status}`)}
        </Badge>
      </div>
      {item.reasoning ? (
        <p className="text-xs">{t("reasoning", { text: item.reasoning })}</p>
      ) : null}
      <Quotes evidence={item.evidence} language={language} limit={3} />
      {(item.flags ?? [])
        .filter((flag): flag is (typeof FLAGS)[number] =>
          (FLAGS as readonly string[]).includes(flag),
        )
        .map((flag) => (
          <p key={flag} className="text-warning text-xs">
            {t(`flags.${flag}`)}
          </p>
        ))}
    </div>
  );
}

function Experience({ experience }: { experience: ExperienceRecord | null }) {
  const t = useTranslations("screening.sheet");
  const duration = useDuration();
  const month = useMonth();
  const total = experience?.total_months ?? 0;
  const seniority = experience?.seniority ?? null;
  const last = experience?.last_relevant;
  return (
    <Section title={t("experience")}>
      {total > 0 ? (
        <p className="font-medium">
          {t("relevant", {
            relevant: duration(experience?.relevant_months ?? 0),
            total: duration(total),
          })}
        </p>
      ) : (
        <p className="text-muted-foreground">{t("noWork")}</p>
      )}
      {last ? (
        <p className="text-xs">
          {experience?.months_since_relevant === 0
            ? t("stillRelevant")
            : t("lastRelevant", { month: month(last) })}
        </p>
      ) : null}
      {seniority ? (
        <div className="grid gap-0.5 text-xs">
          <p>
            {t("seniority", {
              candidate: t(`seniorityLevels.${seniority.candidate as "mid"}`),
              alignment: t(`alignment.${seniority.alignment}`, {
                job: t(`seniorityLevels.${seniority.job as "mid"}`),
              }),
            })}
          </p>
          <p className="text-muted-foreground">{t(`seniorityFrom.${seniority.from}`)}</p>
        </div>
      ) : null}
    </Section>
  );
}

function RequirementRow({
  jobId,
  applicationId,
  item,
  language,
  canManage,
}: {
  jobId: string;
  applicationId: string;
  item: EligibilityItem;
  language: string | null;
  canManage: boolean;
}) {
  const t = useTranslations("screening.sheet");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const field = useId();
  const [asking, setAsking] = useState<"pass" | "fail" | null>(null);
  const [reason, setReason] = useState("");
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: keys.application(applicationId) });
    void queryClient.invalidateQueries({ queryKey: keys.results(jobId) });
    void queryClient.invalidateQueries({ queryKey: keys.summary(jobId) });
  };
  const verify = useMutation({
    mutationFn: (status: "pass" | "fail") =>
      verifyRequirement(applicationId, item.key, { status, reason: reason.trim() }),
    onSuccess: () => {
      setAsking(null);
      setReason("");
      toast.success(t("verified"), {});
      refresh();
    },
    onError: problems.show,
  });
  const undo = useMutation({
    mutationFn: () => clearRequirement(applicationId, item.key),
    onSuccess: () => {
      toast.success(t("cleared"), {});
      refresh();
    },
    onError: problems.show,
  });
  return (
    <li className="grid gap-1.5 px-4 py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-muted-foreground text-xs">{t(`kinds.${item.kind}`)}</span>
        <span className="font-medium">{item.label}</span>
        <Badge tone={REQUIREMENT_TONES[item.status]} className="ml-auto">
          {t(`requirementStatus.${item.status}`)}
        </Badge>
      </div>
      {item.mandatory ? (
        <p className="text-muted-foreground text-xs">
          {t("gatePolicy", { policy: t(`policy.${item.on_fail}`) })}
        </p>
      ) : null}
      <p className="text-xs">{item.reason}</p>
      <ResumeQuote item={item} language={language} />
      {item.verification ? (
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-xs">{t("verifiedBy", { reason: item.verification.reason })}</p>
          {canManage ? (
            <Button
              size="sm"
              variant="ghost"
              disabled={undo.isPending}
              onClick={() => undo.mutate()}
            >
              {t("undo")}
            </Button>
          ) : null}
        </div>
      ) : canManage && asking === null ? (
        // Only the word that would change something: met can be marked not met, and back.
        <div className="flex flex-wrap gap-2">
          {item.status === "pass" ? null : (
            <Button size="sm" variant="secondary" onClick={() => setAsking("pass")}>
              {t("markMet")}
            </Button>
          )}
          {item.status === "fail" ? null : (
            <Button size="sm" variant="ghost" onClick={() => setAsking("fail")}>
              {t("markNotMet")}
            </Button>
          )}
        </div>
      ) : null}
      {asking ? (
        <form
          method="post"
          noValidate
          className="grid gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (reason.trim()) verify.mutate(asking);
          }}
        >
          <Label htmlFor={field}>{t("verifyReason")}</Label>
          <Textarea
            id={field}
            rows={2}
            maxLength={1000}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={!reason.trim() || verify.isPending}>
              {t("verifySave")}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => {
                setAsking(null);
                setReason("");
              }}
            >
              {t("verifyCancel")}
            </Button>
          </div>
        </form>
      ) : null}
    </li>
  );
}

function Decide({
  jobId,
  applicationId,
  name,
}: {
  jobId: string;
  applicationId: string;
  name: string;
}) {
  const t = useTranslations("screening.sheet");
  const stages = useTranslations("candidates.stages");
  const problems = useMessageProblem();
  const queryClient = useQueryClient();
  const emailNote = useEmailNote();
  // The decision being made, and whether it goes against the ranking: the API says so, and then
  // wants a reason (PRD §18).
  const [asking, setAsking] = useState<"shortlist" | "reject" | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const [against, setAgainst] = useState(false);
  const act = useMutation({
    mutationFn: (input: {
      action: ApplicationAction;
      reason: string | null;
      email: EmailText | null;
    }) =>
      actOnApplications(jobId, {
        application_ids: [applicationId],
        action: input.action,
        ...(input.reason ? { reason: input.reason } : {}),
        ...(input.email ? { email: input.email } : {}),
      }),
    onSuccess: (result, { action, email }) => {
      setAsking(null);
      setReviewing(false);
      const stage =
        action === "shortlist" ? "shortlisted" : action === "reject" ? "rejected" : "review";
      const note = emailNote(result.email, email);
      toast.success(t("acted", { name, stage: stages(stage) }), note ? { description: note } : {});
      void queryClient.invalidateQueries({ queryKey: messageKeys.all });
      void queryClient.invalidateQueries({ queryKey: keys.application(applicationId) });
      void queryClient.invalidateQueries({ queryKey: keys.results(jobId) });
      void queryClient.invalidateQueries({ queryKey: keys.summary(jobId) });
      // Shortlisting someone in no round yet starts the first one.
      void queryClient.invalidateQueries({ queryKey: roundKeys.application(applicationId) });
      void queryClient.invalidateQueries({ queryKey: roundKeys.job(jobId) });
    },
    onError: (error, { action }) => {
      if (!isApiProblem(error) || error.code !== "reason-required") problems.show(error);
      else if (action === "review") setReviewing(true);
      else setAgainst(true);
    },
  });
  const choose = (action: "shortlist" | "reject") => {
    setAgainst(false);
    setReviewing(false);
    setAsking(action);
  };
  return (
    <Section title={t("decide")}>
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          aria-keyshortcuts="S"
          disabled={act.isPending}
          onClick={() => choose("shortlist")}
        >
          {t("shortlist")}
        </Button>
        <Button
          size="sm"
          variant="secondary"
          disabled={act.isPending}
          onClick={() => act.mutate({ action: "review", reason: null, email: null })}
        >
          {t("review")}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          aria-keyshortcuts="R"
          disabled={act.isPending}
          onClick={() => choose("reject")}
        >
          {t("reject")}
        </Button>
      </div>
      {reviewing ? (
        <ReviewReason
          name={name}
          pending={act.isPending}
          onSave={(reason) => act.mutate({ action: "review", reason, email: null })}
          onCancel={() => setReviewing(false)}
        />
      ) : null}
      {asking ? (
        <DecisionDialog
          decision={asking === "reject" ? "rejected" : "shortlisted"}
          people={[{ id: applicationId, name }]}
          reasonNeeded={asking === "reject" || against}
          againstRanking={asking === "shortlist" && against}
          pending={act.isPending}
          onDecide={({ reason, email }) =>
            act.mutate({ action: asking, reason: reason || null, email })
          }
          onCancel={() => setAsking(null)}
        />
      ) : null}
    </Section>
  );
}

/** Taking back a decision needs a reason when it goes against the ranking. */
function ReviewReason({
  name,
  pending,
  onSave,
  onCancel,
}: {
  name: string;
  pending: boolean;
  onSave: (reason: string) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("screening.sheet");
  const field = useId();
  const [reason, setReason] = useState("");
  return (
    <form
      method="post"
      noValidate
      className="grid gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (reason.trim()) onSave(reason.trim());
      }}
    >
      <p className="text-muted-foreground text-xs">{t("againstRanking")}</p>
      <Label htmlFor={field}>{t("decideReason")}</Label>
      <Textarea
        id={field}
        rows={2}
        maxLength={1000}
        value={reason}
        onChange={(event) => setReason(event.target.value)}
      />
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={!reason.trim() || pending}>
          {t("reviewSave", { name })}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          {t("verifyCancel")}
        </Button>
      </div>
    </form>
  );
}

function Notes({ candidateId }: { candidateId: string }) {
  const t = useTranslations("screening.sheet");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const field = useId();
  const [body, setBody] = useState("");
  const notes = useQuery({
    queryKey: keys.notes(candidateId),
    queryFn: () => listCandidateNotes(candidateId),
  });
  const add = useMutation({
    mutationFn: () => addCandidateNote(candidateId, body.trim()),
    onSuccess: () => {
      setBody("");
      toast.success(t("noteAdded"), {});
      void queryClient.invalidateQueries({ queryKey: keys.notes(candidateId) });
    },
    onError: problems.show,
  });
  return (
    <Section title={t("notes")}>
      <form
        method="post"
        noValidate
        className="grid gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (body.trim()) add.mutate();
        }}
      >
        <Label htmlFor={field}>{t("noteLabel")}</Label>
        <Textarea
          id={field}
          rows={2}
          maxLength={4000}
          value={body}
          onChange={(event) => setBody(event.target.value)}
        />
        <div>
          <Button type="submit" size="sm" disabled={add.isPending || body.trim() === ""}>
            {t("addNote")}
          </Button>
        </div>
      </form>
      {notes.isError ? (
        <QueryFailed onRetry={() => void notes.refetch()} />
      ) : notes.data && notes.data.length > 0 ? (
        <ul className="grid gap-2">
          {notes.data.map((note) => (
            <li key={note.id} className="grid gap-0.5 border-border border-t pt-2">
              <span className="text-muted-foreground text-xs">
                {t("noteBy", {
                  name: note.author_name,
                  when: format.dateTime(new Date(note.created_at), {
                    dateStyle: "medium",
                    timeStyle: "short",
                  }),
                })}
              </span>
              <span className="whitespace-pre-wrap break-words">{note.body}</span>
            </li>
          ))}
        </ul>
      ) : notes.data ? (
        <p className="text-muted-foreground">{t("noNotes")}</p>
      ) : null}
    </Section>
  );
}

/** What happened to the candidate, in words: each stage change, who gave a reason, and whether
 * it went against the ranking. */
function History({ entries }: { entries: ApplicationScreening["history"] }) {
  const t = useTranslations("screening");
  const stages = useTranslations("candidates.stages");
  if (entries.length === 0) return null;
  const stage = (value: string | null) =>
    value ? stages(value as RankedApplication["stage"]) : "—";
  return (
    <section className="grid gap-1">
      <h3 className="font-medium">{t("evidence.history")}</h3>
      <ul className="grid gap-1 text-xs">
        {entries.map((entry) => (
          <li key={`${entry.created_at}-${entry.action}`}>
            {t("evidence.historyEntry", {
              action: (HISTORY_ACTIONS as readonly string[]).includes(entry.action)
                ? t(`evidence.historyActions.${entry.action as (typeof HISTORY_ACTIONS)[number]}`)
                : entry.action,
              from: stage(entry.from_stage),
              to: stage(entry.to_stage),
            })}
            {entry.override ? ` (${t("evidence.override")})` : null}
            {entry.reason ? ` — ${entry.reason}` : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** A result scored before C8-39: its v1 factors with their quotes, as they were explained. */
function Factors({
  result,
  history,
}: {
  result: ScreeningResult;
  history: ApplicationScreening["history"];
}) {
  const t = useTranslations("screening");
  return (
    <div className="grid gap-5 text-sm">
      <ul className="grid gap-4">
        {FACTORS.map((factor) => {
          const item = result.factors[factor] as
            | {
                score: number;
                evidence?: string[];
                supported?: boolean;
                matched?: string[];
                missing?: string[];
              }
            | undefined;
          if (!item) return null;
          return (
            <li key={factor} className="grid gap-1.5">
              <span className="font-medium">
                {t("evidence.factor", { name: t(`factors.${factor}`), score: item.score })}
              </span>
              {/* The score is in the words above; the bar only shows it. */}
              <div aria-hidden className="h-1.5 overflow-hidden rounded-full bg-surface-muted">
                <div
                  className="h-full rounded-full bg-accent"
                  style={{ width: `${Math.max(0, Math.min(100, item.score))}%` }}
                />
              </div>
              {item.supported === false ? (
                <span className="text-warning text-xs">{t("evidence.unsupported")}</span>
              ) : null}
              {item.matched && item.matched.length > 0 ? (
                <span className="text-xs">
                  {t("evidence.matched", { skills: item.matched.join(", ") })}
                </span>
              ) : null}
              {item.missing && item.missing.length > 0 ? (
                <span className="text-danger text-xs">
                  {t("evidence.missing", { skills: item.missing.join(", ") })}
                </span>
              ) : null}
              {unique(item.evidence ?? []).map((quote) => (
                <span key={quote} className="text-muted-foreground text-xs">
                  {t("evidence.quote", { quote })}
                </span>
              ))}
            </li>
          );
        })}
      </ul>
      {(
        [
          ["strengths", result.strengths],
          ["concerns", result.concerns],
          ["missingRequirements", result.missing],
          ["knockouts", result.knockouts],
        ] as const
      ).map(([title, items]) =>
        items.length > 0 ? (
          <section key={title} className="grid gap-1">
            <h3 className="font-medium">{t(`evidence.${title}`)}</h3>
            <ul className="list-disc pl-5">
              {unique(items).map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </section>
        ) : null,
      )}
      <History entries={history} />
      <SimilarityLine result={result} />
      {result.blind != null ? (
        <p className="text-muted-foreground text-xs">
          {result.blind ? t("evidence.blind") : t("evidence.notBlind")}
        </p>
      ) : null}
      <p className="text-muted-foreground text-xs">
        {t("evidence.model", { model: result.model, prompt: result.prompt_version })}
      </p>
    </div>
  );
}
