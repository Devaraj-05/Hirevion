"use client";

import { CommandPalette, IconButton } from "@hirevion/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { searchCandidates } from "@/candidates/api";
import { candidateHref } from "@/candidates/found";
import { toFragment } from "@/candidates/search-view";
import { evaluationHref } from "@/evaluation/api";
import { type InterviewSummary, listInterviews } from "@/interviews/assigned-api";
import { listJobs } from "@/jobs/api";

const WAIT_MS = 250;
const SHOWN = 6;
/** Jobs and interviews beside the candidates: enough to pick the one that was meant. */
const BESIDE = 4;
const HELD: ReadonlySet<InterviewSummary["status"]> = new Set([
  "completed",
  "evaluating",
  "evaluated",
]);

/** An interview that was held opens its evaluation; any other its place in the job's list. */
function interviewHref(interview: InterviewSummary): string {
  return HELD.has(interview.status)
    ? evaluationHref({ job: interview.job_id, interview: interview.id })
    : `/jobs/${encodeURIComponent(interview.job_id)}?tab=interviews`;
}

/** `value` once it has stayed the same for a moment, so not every letter asks the server. */
function useSettled(value: string): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), WAIT_MS);
    return () => clearTimeout(timer);
  }, [value]);
  return settled;
}

const isMac = () => typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

/**
 * Finding a candidate, a job or an interview from any page: the box at the top of the sidebar, or
 * Ctrl K (⌘ K on a Mac). The first few candidates open their evaluation; the last entry goes on
 * to the search page with all of them and its filters. `jobs` and `interviews` say what else the
 * reader may open; each is a search of its own, so one that fails leaves the others.
 */
export function CandidateSearch({
  compact = false,
  jobs = false,
  interviews = false,
}: {
  compact?: boolean;
  jobs?: boolean;
  interviews?: boolean;
}) {
  const t = useTranslations("shell.candidateSearch");
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [words, setWords] = useState("");
  // The server renders "Ctrl K"; a Mac corrects it once it is known to be one.
  const [mac, setMac] = useState(false);
  const settled = useSettled(words.trim());
  const found = useQuery({
    queryKey: ["candidates", "quick-search", settled],
    queryFn: () => searchCandidates({ words: settled, limit: SHOWN }),
    enabled: open && settled !== "",
    placeholderData: keepPreviousData,
    staleTime: 10_000,
  });
  const beside = { q: settled, limit: BESIDE };
  const foundJobs = useQuery({
    queryKey: ["jobs", "quick-search", settled],
    queryFn: () => listJobs(beside),
    enabled: jobs && open && settled !== "",
    placeholderData: keepPreviousData,
    staleTime: 10_000,
  });
  const foundInterviews = useQuery({
    queryKey: ["interviews", "quick-search", settled],
    queryFn: () => listInterviews(beside),
    enabled: interviews && open && settled !== "",
    placeholderData: keepPreviousData,
    staleTime: 10_000,
  });

  useEffect(() => {
    // The narrow window's button is the same search: one listener is enough.
    if (compact) return;
    setMac(isMac());
    const pressed = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "k" || event.altKey || event.shiftKey) return;
      if (!(isMac() ? event.metaKey : event.ctrlKey)) return;
      event.preventDefault();
      setOpen(true);
    };
    window.addEventListener("keydown", pressed);
    return () => window.removeEventListener("keydown", pressed);
  }, [compact]);

  function show(next: boolean) {
    setOpen(next);
    if (!next) setWords("");
  }
  const typed = words.trim();
  const people = typed ? (found.data?.items ?? []) : [];
  const roles = typed ? (foundJobs.data?.items ?? []) : [];
  const talks = typed ? (foundInterviews.data?.items ?? []) : [];
  const waiting =
    typed !== settled ||
    [found, foundJobs, foundInterviews].some((one) => one.isFetching && !one.data);
  const palette = (
    <CommandPalette
      open={open}
      onOpenChange={show}
      label={t("label")}
      placeholder={t("placeholder")}
      emptyLabel={
        !typed ? t("start") : found.isError ? t("failed") : waiting ? t("searching") : t("nobody")
      }
      query={{ value: words, onChange: setWords }}
      groups={[
        ...(people.length > 0
          ? [
              {
                heading: t("candidates"),
                items: [
                  ...people.map((person) => ({
                    id: person.id,
                    label: person.name,
                    hint: person.applications[0]?.job_title ?? person.headline ?? "",
                    onSelect: () =>
                      router.push(
                        candidateHref(person) ?? `/candidates${toFragment({ words: person.name })}`,
                      ),
                  })),
                  {
                    id: "all",
                    label: t("all", { words: typed }),
                    onSelect: () => router.push(`/candidates${toFragment({ words: typed })}`),
                  },
                ],
              },
            ]
          : []),
        ...(roles.length > 0
          ? [
              {
                heading: t("jobs"),
                items: roles.map((job) => ({
                  id: job.id,
                  label: job.title,
                  hint: job.reference,
                  onSelect: () => router.push(`/jobs/${encodeURIComponent(job.id)}`),
                })),
              },
            ]
          : []),
        ...(talks.length > 0
          ? [
              {
                heading: t("interviews"),
                items: talks.map((interview) => ({
                  id: interview.id,
                  label: interview.candidate.name,
                  hint: `${interview.reference} · ${interview.job_title}`,
                  onSelect: () => router.push(interviewHref(interview)),
                })),
              },
            ]
          : []),
      ]}
    />
  );
  if (compact) {
    return (
      <>
        <IconButton
          label={t("label")}
          icon={<Search aria-hidden />}
          onClick={() => setOpen(true)}
        />
        {palette}
      </>
    );
  }
  return (
    <>
      <button
        type="button"
        aria-keyshortcuts={mac ? "Meta+K" : "Control+K"}
        onClick={() => setOpen(true)}
        className="flex h-9 w-full items-center gap-2.5 rounded-lg border border-border bg-surface px-2.5 text-left text-muted-foreground text-sm transition-colors duration-150 hover:text-foreground"
      >
        <Search className="size-4 shrink-0" aria-hidden />
        <span className="min-w-0 flex-1 truncate">{t("label")}</span>
        <kbd aria-hidden className="shrink-0 font-sans text-xs">
          {mac ? "⌘ K" : "Ctrl K"}
        </kbd>
      </button>
      {palette}
    </>
  );
}
