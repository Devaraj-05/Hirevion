"use client";

import { cn } from "@hirevion/ui";
import { useFormatter } from "next-intl";

export interface Segment<T extends string> {
  value: T;
  label: string;
  /** How many the view holds, once known. */
  count?: number | undefined;
}

/** A choice between views of one list, as a segmented control; each can say how many it holds. */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: readonly Segment<T>[];
  value: T;
  onChange: (value: T) => void;
}) {
  const format = useFormatter();
  return (
    <fieldset className="m-0 inline-flex min-w-0 max-w-full gap-0.5 overflow-x-auto rounded-[0.625rem] border-0 bg-surface-sunken p-0.5">
      <legend className="sr-only">{label}</legend>
      {options.map((option) => {
        const on = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(option.value)}
            className={cn(
              "inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-lg px-3 font-medium text-[0.8125rem] transition-[background-color,box-shadow,color] duration-200",
              on
                ? "bg-surface text-foreground shadow-[var(--shadow-sm)] ring-1 ring-black/[0.04] dark:ring-white/[0.06]"
                : "text-foreground/80 hover:text-foreground",
            )}
          >
            {option.label}
            {option.count === undefined ? null : (
              <>
                {" "}
                <span className="text-muted-foreground tabular-nums">
                  {format.number(option.count)}
                </span>
              </>
            )}
          </button>
        );
      })}
    </fieldset>
  );
}
