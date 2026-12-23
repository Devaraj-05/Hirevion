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

const WAIT_MS = 250;
const SHOWN = 6;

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
 * Finding a candidate from any page: the box at the top of the sidebar, or Ctrl K (⌘ K on a Mac).
 * The first few results open their evaluation; the last entry goes on to the search page with all
 * of them and its filters.
 */
export function CandidateSearch({ compact = false }: { compact?: boolean }) {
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
  const waiting = typed !== settled || (found.isFetching && !found.data);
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
      groups={
        people.length > 0
          ? [
              {
                heading: t("candidates"),
                items: people.map((person) => ({
                  id: person.id,
                  label: person.name,
                  hint: person.applications[0]?.job_title ?? person.headline ?? "",
                  onSelect: () =>
                    router.push(
                      candidateHref(person) ?? `/candidates${toFragment({ words: person.name })}`,
                    ),
                })),
              },
              {
                heading: t("more"),
                items: [
                  {
                    id: "all",
                    label: t("all", { words: typed }),
                    onSelect: () => router.push(`/candidates${toFragment({ words: typed })}`),
                  },
                ],
              },
            ]
          : []
      }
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
