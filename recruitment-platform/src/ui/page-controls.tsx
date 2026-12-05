"use client";

import { Button, NativeSelect } from "@hirevion/ui";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useId } from "react";

export const PAGE_SIZES = [25, 50, 100] as const;
export type PageSize = (typeof PAGE_SIZES)[number];

/**
 * Paging for a long list: "26–50 of 312", rows per page, previous and next. The API pages by
 * cursor, so the caller keeps the page index (`useCursorPage`) and, when it can, the total.
 */
export function PageControls({
  pageIndex,
  pageSize,
  rowsOnPage,
  total,
  hasPrevious,
  hasNext,
  onPrevious,
  onNext,
  onPageSize,
}: {
  pageIndex: number;
  pageSize: number;
  rowsOnPage: number;
  total?: number | undefined;
  hasPrevious: boolean;
  hasNext: boolean;
  onPrevious: () => void;
  onNext: () => void;
  onPageSize: (size: PageSize) => void;
}) {
  const t = useTranslations("ui.pages");
  const format = useFormatter();
  const id = useId();
  if (!hasPrevious && !hasNext && (total ?? rowsOnPage) <= PAGE_SIZES[0]) return null;
  const first = pageIndex * pageSize + (rowsOnPage > 0 ? 1 : 0);
  const last = pageIndex * pageSize + rowsOnPage;
  const range =
    total === undefined
      ? t("range", { first: format.number(first), last: format.number(last) })
      : t("rangeOf", {
          first: format.number(first),
          last: format.number(last),
          total: format.number(total),
        });
  return (
    <nav
      aria-label={t("label")}
      className="flex flex-wrap items-center justify-between gap-3 px-1 text-muted-foreground text-sm"
    >
      <span className="tabular-nums" aria-live="polite">
        {range}
      </span>
      <div className="flex items-center gap-3">
        <label htmlFor={id} className="text-xs">
          {t("perPage")}
        </label>
        <NativeSelect
          id={id}
          className="h-8 w-20"
          value={String(pageSize)}
          onChange={(event) => onPageSize(Number(event.target.value) as PageSize)}
          options={PAGE_SIZES.map((size) => ({ value: String(size), label: String(size) }))}
        />
        <div className="flex gap-1">
          <Button
            variant="secondary"
            size="sm"
            disabled={!hasPrevious}
            onClick={onPrevious}
            aria-label={t("previous")}
          >
            <ChevronLeft className="size-4" aria-hidden />
          </Button>
          <Button
            variant="secondary"
            size="sm"
            disabled={!hasNext}
            onClick={onNext}
            aria-label={t("next")}
          >
            <ChevronRight className="size-4" aria-hidden />
          </Button>
        </div>
      </div>
    </nav>
  );
}
