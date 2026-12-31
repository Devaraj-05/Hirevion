"use client";

import { Skeleton } from "@hirevion/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { InterviewCost } from "@/costs/interview-cost";
import { HelpHistory } from "@/help/help-history";
import { type Interview, interviewKeys } from "@/interviews/assigned-api";
import { EvaluationCard } from "@/interviews/evaluation-card";
import { InterviewSummary } from "@/interviews/interview-summary";
import { ResultControl } from "@/interviews/result-control";
import { CandidateEmails } from "@/messages/candidate-emails";
import { SectionTabs } from "@/page/section-tabs";
import { getReviewMedia, reviewKeys } from "@/review/api";
import { EvidenceJumpContext } from "@/review/jump-context";
import { CodePanel, NotesPanel, TranscriptPanel } from "@/review/panels";
import { MediaPlayer } from "@/review/player";
import { ScoresPanel } from "@/review/scores-panel";
import { timelineEnd } from "@/review/sync";
import { BlindForm } from "@/scoring/blind-form";
import { ScoreSheets } from "@/scoring/score-sheets";
import { TechnicalLink } from "@/support/technical-desk";
import { AfterHire } from "./after-hire";
import { evaluationHref } from "./api";
import { WorthChecking } from "./attention";
import { CandidateFeedback } from "./candidate-feedback";
import { CodingReview } from "./coding-review";
import { ConsentGiven, NotRecorded } from "./consent";
import { DecisionQueue } from "./decision-queue";
import { EndedNotice } from "./ended";
import type { EvaluationAccess } from "./evaluation-page";
import { heldAt } from "./finished-interviews";
import { IdentityCheck } from "./identity";
import { ProctoringTab } from "./proctoring";
import { OverallScore, useDuration } from "./score";

const TABS = ["summary", "conversation", "proctoring", "code", "feedback"] as const;
type Tab = (typeof TABS)[number];

/** Whether the interview set a coding question (C8-11): only then is there code to read. */
function hadCoding(interview: Interview): boolean {
  const coding = interview.policy.coding;
  return typeof coding === "object" && coding !== null && "enabled" in coding
    ? coding.enabled === true
    : false;
}

/**
 * One interview's evaluation (C8-27): who, for which job, when and how long, the AI's score and
 * the Result above the tabs; the tabs follow the address (`?tab=`) and stay mounted once opened,
 * so the recording keeps its place while the reader looks at the proctoring. A time anywhere on
 * the page opens the conversation there (`?tab=conversation&t=<ms>`).
 *
 * A reader who was asked to score the interview by themselves (C9, Q73) sees only that form
 * until they send it: the score, the result and everyone else's view would sway them.
 */
export function InterviewEvaluation({
  interview,
  jobId,
  access,
}: {
  interview: Interview;
  jobId: string | undefined;
  access: EvaluationAccess;
}) {
  const t = useTranslations("evaluation");
  const router = useRouter();
  const search = useSearchParams();
  const job = jobId ?? interview.job_id;
  const tabs = TABS.filter(
    (tab) =>
      (tab !== "proctoring" || access.events) &&
      (tab !== "code" || hadCoding(interview)) &&
      (tab !== "feedback" || access.feedback),
  );
  const asked = search.get("tab");
  const shown: Tab = tabs.find((tab) => tab === asked) ?? "summary";
  const [opened, setOpened] = useState<ReadonlySet<Tab>>(() => new Set([shown]));
  if (!opened.has(shown)) setOpened(new Set(opened).add(shown));

  const listen = useCallback(
    (ms: number) => {
      router.push(evaluationHref({ job, interview: interview.id, tab: "conversation", t: ms }), {
        scroll: false,
      });
    },
    [router, job, interview.id],
  );

  if (interview.score_hidden) {
    return (
      <div className="grid gap-6">
        <Header interview={interview} canOpenJob={access.pickJob} />
        <BlindForm id={interview.id} />
      </div>
    );
  }

  return (
    <EvidenceJumpContext.Provider value={listen}>
      <div className="grid gap-6">
        <div className="grid gap-3">
          {interview.hiring_status ? <DecisionQueue interviewId={interview.id} /> : null}
          <Header interview={interview} canOpenJob={access.pickJob} />
          <EndedNotice reason={interview.ended_reason} />
        </div>
        <div>
          <SectionTabs
            label={t("tabs.label", { name: interview.candidate.name })}
            tabs={tabs.map((tab) => ({
              href: evaluationHref({
                job,
                interview: interview.id,
                tab: tab === "summary" ? undefined : tab,
              }),
              label: t(`tabs.${tab}`),
              active: tab === shown,
            }))}
          />
          {tabs
            .filter((tab) => opened.has(tab))
            .map((tab) => (
              <div key={tab} hidden={tab !== shown}>
                {tab === "summary" ? (
                  // The evaluation card's parts span two columns of their host: every part
                  // here spans both, so all of them are the page's full width.
                  <div className="grid gap-4 lg:grid-cols-2">
                    <div className="grid gap-4 lg:col-span-2">
                      <InterviewSummary interviewId={interview.id} reportHref={null} />
                      <WorthChecking id={interview.id} canManage={access.manage} />
                      {access.manage ? <HelpHistory interviewId={interview.id} /> : null}
                      {access.events ? (
                        <IdentityCheck interviewId={interview.id} canDecide={access.manage} />
                      ) : null}
                      <ConsentGiven interviewId={interview.id} />
                      {access.candidates ? (
                        <div className="surface-card p-5">
                          <CandidateEmails
                            applicationId={interview.application_id}
                            canManage={access.manageCandidates}
                          />
                        </div>
                      ) : null}
                    </div>
                    <EvaluationCard id={interview.id} canRerun={access.rerun} />
                    <div className="grid gap-4 lg:col-span-2">
                      <ScoresPanel id={interview.id} canModify={access.modifyScores} />
                      <ScoreSheets id={interview.id} canChoose={access.pickJob} />
                      {access.costs ? <InterviewCost interviewId={interview.id} /> : null}
                      {access.manage ? <TechnicalLink interviewId={interview.id} /> : null}
                    </div>
                  </div>
                ) : tab === "conversation" ? (
                  <Conversation interview={interview} active={shown === tab} />
                ) : tab === "proctoring" ? (
                  <ProctoringTab
                    id={interview.id}
                    anchor={interview.started_at ?? null}
                    canReview={access.reviewEvents}
                    onJump={listen}
                  />
                ) : tab === "code" ? (
                  <div className="grid gap-4">
                    <CodingReview id={interview.id} />
                    <CodePanel id={interview.id} />
                  </div>
                ) : (
                  <CandidateFeedback
                    id={interview.id}
                    name={interview.candidate.name}
                    canRelease={access.release}
                  />
                )}
              </div>
            ))}
        </div>
      </div>
    </EvidenceJumpContext.Provider>
  );
}

/** The candidate, the job, when and how long, the AI's score and the Result. */
function Header({ interview, canOpenJob }: { interview: Interview; canOpenJob: boolean }) {
  const t = useTranslations("evaluation.header");
  const format = useFormatter();
  const duration = useDuration();
  const queryClient = useQueryClient();
  const heading = useId();
  const end = interview.ended_at ?? interview.completed_at ?? null;
  const length =
    interview.started_at && end ? Date.parse(end) - Date.parse(interview.started_at) : null;
  const meta = [
    format.dateTime(heldAt(interview), { dateStyle: "medium", timeStyle: "short" }),
    length !== null && length > 0
      ? duration(length < 60_000 ? length : Math.round(length / 60_000) * 60_000)
      : null,
  ].filter((part): part is string => part !== null);

  return (
    <section
      aria-labelledby={heading}
      className="surface-card grid gap-5 p-5 md:grid-cols-[minmax(0,1fr)_auto] md:items-center"
    >
      <div className="grid min-w-0 gap-1">
        <h2 id={heading} className="truncate font-semibold text-2xl leading-tight tracking-tight">
          {interview.candidate.name}
        </h2>
        <p className="truncate text-muted-foreground text-sm">
          {[interview.candidate_email, interview.reference].filter(Boolean).join(" · ")}
        </p>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm">
          {canOpenJob ? (
            <Link
              href={`/jobs/${encodeURIComponent(interview.job_id)}?tab=evaluation`}
              className="font-medium text-accent hover:underline"
            >
              {interview.job_title}
            </Link>
          ) : (
            <span className="font-medium">{interview.job_title}</span>
          )}
          {meta.map((part) => (
            <span key={part} className="text-muted-foreground tabular-nums">
              <span aria-hidden className="mr-2">
                {"·"}
              </span>
              {part}
            </span>
          ))}
        </p>
      </div>
      <dl className="flex flex-wrap items-start gap-x-8 gap-y-3">
        <div className="grid gap-1">
          <dt className="text-muted-foreground text-xs uppercase tracking-[0.08em]">
            {t("score")}
          </dt>
          <dd className="text-lg">
            <OverallScore
              of={interview}
              none={<span className="text-muted-foreground text-sm">{t("notScored")}</span>}
            />
          </dd>
        </div>
        {interview.hiring_status && !interview.score_hidden ? (
          <div className="grid gap-1">
            <dt className="text-muted-foreground text-xs uppercase tracking-[0.08em]">
              {t("result")}
            </dt>
            <dd>
              <ResultControl
                shortcuts
                interview={interview}
                onSaved={() => {
                  void queryClient.invalidateQueries({
                    queryKey: interviewKeys.detail(interview.id),
                  });
                  void queryClient.invalidateQueries({ queryKey: interviewKeys.list });
                  void queryClient.invalidateQueries({ queryKey: interviewKeys.dashboard });
                }}
              />
            </dd>
          </div>
        ) : null}
        {interview.hiring_status === "selected" ? (
          <AfterHire applicationId={interview.application_id} />
        ) : null}
      </dl>
    </section>
  );
}

/** The recording with the transcript under it and the notes beside it (PRD §71). `?t=<ms>`
 * moves it to a moment; leaving the tab pauses it. */
function Conversation({ interview, active }: { interview: Interview; active: boolean }) {
  const t = useTranslations("evaluation");
  const id = interview.id;
  const asked = Number(useSearchParams().get("t"));
  const moment = Number.isFinite(asked) && asked > 0 ? asked : null;
  const [offset, setOffset] = useState(moment ?? 0);
  const [playing, setPlaying] = useState(false);
  const [seekRevision, setSeekRevision] = useState(0);
  const media = useQuery({
    queryKey: reviewKeys.media(id),
    queryFn: () => getReviewMedia(id),
    // The links last five minutes: ask again only when a file stops loading.
    staleTime: Number.POSITIVE_INFINITY,
    refetchOnWindowFocus: false,
  });
  const jump = useCallback((ms: number) => {
    setOffset(Math.max(0, ms));
    setSeekRevision((revision) => revision + 1);
  }, []);
  const expired = useCallback(() => {
    void media.refetch().then(() => setSeekRevision((revision) => revision + 1));
  }, [media]);
  // A moment from elsewhere on the page (an event, an app, a quote) moves the player there.
  useEffect(() => {
    if (moment !== null) jump(moment);
  }, [moment, jump]);
  useEffect(() => {
    if (!active) setPlaying(false);
  }, [active]);
  const end = useMemo(() => {
    const tracks = (media.data?.tracks ?? []).map((track) => ({
      started_at: track.started_at ?? null,
      duration_ms: track.duration_ms ?? null,
      timeline: track.timeline ?? null,
    }));
    return timelineEnd(media.data?.anchor ?? null, tracks, 0);
  }, [media.data]);

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="grid min-w-0 gap-4 self-start">
        {media.isPending ? (
          <Skeleton className="aspect-video w-full rounded-2xl" />
        ) : media.data ? (
          <MediaPlayer
            media={media.data}
            linksIssuedAt={media.dataUpdatedAt}
            offset={offset}
            playing={playing}
            seekRevision={seekRevision}
            end={end}
            onOffset={setOffset}
            onSeek={jump}
            onPlayingChange={setPlaying}
            onExpired={expired}
          />
        ) : (
          <p className="surface-card px-5 py-4 text-muted-foreground text-sm">{t("mediaFailed")}</p>
        )}
        <NotRecorded policy={interview.policy} />
        <TranscriptPanel id={id} offset={offset} onJump={jump} />
      </div>
      <aside className="grid min-w-0 gap-4 self-start xl:sticky xl:top-20">
        <NotesPanel id={id} offset={offset} />
      </aside>
    </div>
  );
}
