"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, cn, Sheet, SheetContent, Skeleton } from "@hirevion/ui";
import { useInfiniteQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import { downloadHref, getResumePreview } from "./api";
import { keys } from "./queries";

/** Why the API won't open a file, in words; anything else is a failure to try again. */
const REFUSALS = ["quarantined", "not-scanned", "file-changed", "document-not-found"] as const;

/**
 * A candidate's resume, to read without downloading it (ADR-0106): pictures of its pages, or its
 * words. The upload is untrusted, so the API draws the pages and sends only the drawings; the file
 * itself is never opened here, only downloaded. Each opening is checked and audited, so it is read
 * once per opening and not kept.
 */
export function ResumePreview({
  documentId,
  name,
  onClose,
}: {
  documentId: string;
  /** The candidate's name, when the caller has it, for the title while it loads. */
  name?: string | undefined;
  onClose: () => void;
}) {
  const t = useTranslations("candidates.resumePreview");
  const [chosen, setChosen] = useState<"pages" | "text" | null>(null);
  const preview = useInfiniteQuery({
    queryKey: keys.resumePreview(documentId),
    queryFn: ({ pageParam }) => getResumePreview(documentId, pageParam),
    initialPageParam: 1,
    getNextPageParam: (last) => last.next_page,
    staleTime: Number.POSITIVE_INFINITY,
    gcTime: 0,
    retry: false,
  });
  const first = preview.data?.pages[0];
  const pages = preview.data?.pages.flatMap((part) => part.pages) ?? [];
  const person = first?.candidate?.name ?? name;
  const view = pages.length === 0 ? "text" : (chosen ?? "pages");
  const code = isApiProblem(preview.error) ? preview.error.code : null;
  const refusal = REFUSALS.find((one) => one === code);
  const drawable = /^(application\/pdf|image\/)/.test(first?.content_type ?? "");

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent
        className="w-[min(52rem,100vw)]"
        title={person ? t("title", { name: person }) : t("untitled")}
        {...(first?.filename ? { description: first.filename } : {})}
        closeLabel={t("close")}
        footer={
          first ? (
            <div className="flex w-full flex-wrap items-center justify-between gap-3">
              <p className="text-muted-foreground text-xs">{t("recorded")}</p>
              <Button asChild variant="secondary">
                <a href={downloadHref(documentId)} download>
                  <Download className="size-4" aria-hidden />
                  {t("download")}
                </a>
              </Button>
            </div>
          ) : undefined
        }
      >
        {preview.isPending ? (
          <Skeleton className="aspect-[1/1.414] w-full" />
        ) : !first ? (
          refusal ? (
            <p role="alert" className="text-sm">
              {t(`refused.${refusal}`)}
            </p>
          ) : (
            <QueryFailed onRetry={() => void preview.refetch()} />
          )
        ) : (
          <div className="grid gap-4">
            {pages.length > 0 && first.text ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <fieldset className="m-0 inline-flex gap-0.5 rounded-[0.625rem] border-0 bg-surface-sunken p-0.5">
                  <legend className="sr-only">{t("view")}</legend>
                  {(["pages", "text"] as const).map((one) => (
                    <button
                      key={one}
                      type="button"
                      aria-pressed={view === one}
                      onClick={() => setChosen(one)}
                      className={cn(
                        "inline-flex h-8 items-center rounded-lg px-3.5 font-medium text-[0.8125rem] transition-[background-color,box-shadow,color] duration-200",
                        view === one
                          ? "bg-surface text-foreground shadow-[var(--shadow-sm)] ring-1 ring-black/[0.04] dark:ring-white/[0.06]"
                          : "text-foreground/80 hover:text-foreground",
                      )}
                    >
                      {t(one)}
                    </button>
                  ))}
                </fieldset>
                <span className="text-muted-foreground text-xs tabular-nums">
                  {t("pageCount", { count: first.page_count })}
                </span>
              </div>
            ) : null}
            {view === "pages" ? (
              // biome-ignore lint/a11y/noNoninteractiveTabindex: pages that scroll must be reachable by keyboard.
              <section aria-label={t("pagesLabel")} tabIndex={0} className="grid gap-4">
                {pages.map((page) => (
                  // biome-ignore lint/performance/noImgElement: a drawing sent inline, not a file to optimise.
                  <img
                    key={page.number}
                    src={page.image}
                    alt={t("pageAlt", { number: page.number, total: first.page_count })}
                    className="h-auto w-full rounded-md border border-border bg-white"
                  />
                ))}
                {preview.hasNextPage ? (
                  <Button
                    variant="secondary"
                    className="justify-self-center"
                    disabled={preview.isFetchingNextPage}
                    onClick={() => void preview.fetchNextPage()}
                  >
                    {preview.isFetchingNextPage ? t("loadingMore") : t("more")}
                  </Button>
                ) : null}
                {preview.isFetchNextPageError ? (
                  <p role="alert" className="text-danger text-sm">
                    {t("moreFailed")}
                  </p>
                ) : null}
              </section>
            ) : first.text ? (
              <>
                {pages.length === 0 && drawable ? (
                  <p role="note" className="text-sm">
                    {t("notDrawn")}
                  </p>
                ) : null}
                <p className="text-muted-foreground text-xs">{t("textNote")}</p>
                {/* biome-ignore lint/a11y/noNoninteractiveTabindex: text that scrolls must be reachable by keyboard. */}
                <section aria-label={t("textLabel")} tabIndex={0}>
                  <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
                    {first.text}
                  </p>
                </section>
              </>
            ) : (
              <p className="text-sm">{t("nothing")}</p>
            )}
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
