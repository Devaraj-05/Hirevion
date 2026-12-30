import { cn } from "@hirevion/ui";
import { useFormatter } from "next-intl";

const COLUMNS: Record<number, string> = {
  2: "grid-cols-2",
  3: "grid-cols-3",
  4: "grid-cols-4",
  5: "grid-cols-5",
  // Six are two rows of three until there is room for one row.
  6: "grid-cols-3 lg:grid-cols-6 max-lg:[&>*:nth-child(3)]:border-e-0 max-lg:[&>*:nth-child(n+4)]:border-t max-lg:[&>*:nth-child(n+4)]:border-separator",
};

/**
 * A row of counts in one grouped card, each a number over its name; a zero is quieter. The
 * names come first in the markup, so a screen reader reads "Resumes, 30".
 */
export function Figures({
  label,
  items,
}: {
  label: string;
  items: readonly { key: string; label: string; value: number }[];
}) {
  const format = useFormatter();
  return (
    <dl
      aria-label={label}
      className={cn(
        "surface-card grid divide-x divide-separator",
        COLUMNS[items.length] ?? "grid-cols-5",
      )}
    >
      {items.map((item) => (
        <div
          key={item.key}
          className="flex min-w-0 flex-col-reverse justify-end gap-0.5 px-5 py-3.5"
        >
          <dt className="text-muted-foreground text-xs">{item.label}</dt>
          <dd
            className={cn(
              "font-semibold text-[1.25rem] tabular-nums leading-7",
              item.value === 0 && "text-muted-foreground",
            )}
          >
            {format.number(item.value)}
          </dd>
        </div>
      ))}
    </dl>
  );
}
