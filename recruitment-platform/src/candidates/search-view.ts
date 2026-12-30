"use client";

import { useEffect, useState } from "react";
import { type PageAt, readPageAt } from "@/data/use-list-page";
import type { HiringStatus } from "./api";

/** What the search page looks for. */
export interface SearchView {
  words: string;
  jobId: string;
  roundId: string;
  status: HiringStatus | "";
  skill: string;
}

const EMPTY: SearchView = { words: "", jobId: "", roundId: "", status: "", skill: "" };
const FIRST: PageAt = readPageAt(null, null);
const KEYS = {
  words: "q",
  jobId: "job",
  roundId: "round",
  status: "status",
  skill: "skill",
} as const satisfies Record<keyof SearchView, string>;

export const STATUSES = [
  "under_review",
  "shortlisted",
  "interview_invited",
  "interview_started",
  "interview_completed",
  "additional_review",
  "selected",
  "rejected",
  "on_hold",
] as const satisfies readonly HiringStatus[];

/**
 * The view as the address's fragment ("#q=asha"). A browser never sends the part after "#", so a
 * name or phone number typed here reaches no server's log, and a reload or Back still brings the
 * same search.
 */
export function toFragment(view: Partial<SearchView>, at?: PageAt): string {
  const params = new URLSearchParams();
  for (const [key, name] of Object.entries(KEYS)) {
    const value = view[key as keyof SearchView]?.trim();
    if (value) params.set(name, value);
  }
  if (at && at.index > 0) params.set("page", String(at.index + 1));
  if (at && at.size !== FIRST.size) params.set("size", String(at.size));
  const text = params.toString();
  return text ? `#${text}` : "";
}

export function fromFragment(fragment: string): SearchView {
  const params = new URLSearchParams(fragment.replace(/^#/, ""));
  const status = params.get(KEYS.status) ?? "";
  return {
    ...EMPTY,
    words: params.get(KEYS.words) ?? "",
    jobId: params.get(KEYS.jobId) ?? "",
    roundId: params.get(KEYS.roundId) ?? "",
    status: (STATUSES as readonly string[]).includes(status) ? (status as HiringStatus) : "",
    skill: params.get(KEYS.skill) ?? "",
  };
}

/** Which page of the results the address asks for. */
export function pageInFragment(fragment: string): PageAt {
  const params = new URLSearchParams(fragment.replace(/^#/, ""));
  return readPageAt(params.get("page"), params.get("size"));
}

/** The view in the address with the page of its results, and changing either. `ready` is false until the browser has said what is
 * after the "#", which the server never sees. */
export function useSearchView() {
  const [view, setView] = useState<SearchView>(EMPTY);
  const [at, setAt] = useState<PageAt>(FIRST);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const read = () => {
      setView(fromFragment(window.location.hash));
      setAt(pageInFragment(window.location.hash));
      setReady(true);
    };
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);
  const show = (next: SearchView, page: PageAt) => {
    setView(next);
    setAt(page);
    window.history.replaceState(
      window.history.state,
      "",
      `${window.location.pathname}${toFragment(next, page)}`,
    );
  };
  return {
    view,
    // Another search starts at its first page.
    change: (next: Partial<SearchView>) => show({ ...view, ...next }, { ...at, index: 0 }),
    address: { at, write: (page: PageAt) => show(view, page) },
    ready,
  } as const;
}
