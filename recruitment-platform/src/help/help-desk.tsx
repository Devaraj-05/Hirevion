"use client";

import { Button } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { LifeBuoy } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useFormatter, useNow, useTranslations } from "next-intl";
import { useEffect } from "react";
import { helpKeys, listWaitingHelp, type WaitingHelp } from "./api";
import { HelpDialog } from "./help-dialog";

/** "At once" for a page that asks: a candidate who waits is shown within this time. */
const POLL_MS = 5_000;
/** The most shown at once; the others follow as these are answered. */
const SHOWN = 3;

/**
 * Candidates who ask for a person (ADR-0116), on every page of the recruiter app: a bar over the
 * page with who, for which job and about what, the count in the browser tab's title, and the
 * conversation in a dialog (`?help=<request>` opens it, as the email's link does).
 */
export function HelpDesk() {
  const t = useTranslations("help");
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const opened = search.get("help");
  const waiting = useQuery({
    queryKey: helpKeys.waiting,
    queryFn: listWaitingHelp,
    refetchInterval: POLL_MS,
    // A recruiter works in other windows too: the tab's title has to say it there.
    refetchIntervalInBackground: true,
    staleTime: 0,
    retry: false,
  });
  const items = waiting.data ?? [];
  useTitleCount(items.length, pathname);

  const open = (id: string | null) => {
    const query = new URLSearchParams(search);
    if (id) query.set("help", id);
    else query.delete("help");
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  };

  return (
    <>
      {/* Always there, so that a screen reader hears what appears in it. */}
      <section
        aria-label={t("label")}
        aria-live="assertive"
        className="sticky top-14 z-20 md:top-0"
      >
        {items.length > 0 ? (
          <ul className="border-warning/40 border-b bg-warning-subtle">
            {items.slice(0, SHOWN).map((item) => (
              <Waiting key={item.id} item={item} onOpen={() => open(item.id)} />
            ))}
            {items.length > SHOWN ? (
              <li className="px-6 py-2 text-sm lg:px-10">
                {t("more", { count: items.length - SHOWN })}
              </li>
            ) : null}
          </ul>
        ) : null}
      </section>
      {opened ? <HelpDialog key={opened} id={opened} onClose={() => open(null)} /> : null}
    </>
  );
}

function Waiting({ item, onOpen }: { item: WaitingHelp; onOpen: () => void }) {
  const t = useTranslations("help");
  const format = useFormatter();
  const now = useNow({ updateInterval: 15_000 });
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-6 py-2.5 text-sm lg:px-10">
      <LifeBuoy aria-hidden className="size-4 shrink-0 text-warning" />
      <p className="min-w-0 flex-1">
        <span className="font-semibold">{t("asks", { name: item.candidate_name })}</span>{" "}
        {item.waiting_until ? t("waits") : null}{" "}
        <span className="text-muted-foreground">
          {[t(`reasons.${item.reason}`), item.job_title].join(" · ")}
          {" · "}
          <time dateTime={item.created_at}>
            {format.relativeTime(new Date(item.created_at), {
              now: new Date(Math.max(now.getTime(), Date.parse(item.created_at))),
            })}
          </time>
        </span>
      </p>
      <Button
        size="sm"
        onClick={onOpen}
        aria-label={t("answerName", { name: item.candidate_name })}
      >
        {t("answer")}
      </Button>
    </li>
  );
}

/** "(2) Interviews": seen from another tab or window. Each page sets its own title after it
 * loads, so the count is put back when that happens. */
function useTitleCount(count: number, pathname: string) {
  // biome-ignore lint/correctness/useExhaustiveDependencies: another page has another title.
  useEffect(() => {
    const plain = () => document.title.replace(/^\(\d+\) /, "");
    if (count === 0) {
      if (document.title !== plain()) document.title = plain();
      return;
    }
    const mark = () => {
      const marked = `(${count}) ${plain()}`;
      if (document.title !== marked) document.title = marked;
    };
    mark();
    const observer = new MutationObserver(mark);
    observer.observe(document.head, { childList: true, subtree: true, characterData: true });
    return () => {
      observer.disconnect();
      document.title = plain();
    };
  }, [count, pathname]);
}
