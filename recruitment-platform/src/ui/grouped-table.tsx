import { cn, Skeleton } from "@hirevion/ui";
import type { KeyboardEvent, ReactNode } from "react";
import { shortcutKey } from "@/shortcuts/keys";

export interface GroupedColumn<T> {
  id: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  /** Numbers and row actions sit at the end. */
  align?: "start" | "end";
  className?: string;
}

/**
 * A list as one grouped-inset table: a white rounded group with hairline rows, the way a Mac
 * app lists things. Loading shows placeholder rows; no rows shows `empty` in the group.
 */
export function GroupedTable<T>({
  caption,
  columns,
  rows,
  getRowId,
  empty,
  footer,
  loading = false,
  rowKeys,
}: {
  caption: string;
  columns: readonly GroupedColumn<T>[];
  rows: readonly T[];
  getRowId: (row: T) => string;
  empty?: ReactNode;
  footer?: ReactNode;
  loading?: boolean;
  /** Single-key shortcuts for the row that has the focus (J and K move it), by key. */
  rowKeys?: Readonly<Record<string, (row: T) => void>>;
}) {
  const pressed = (event: KeyboardEvent<HTMLTableRowElement>, row: T) => {
    const run = rowKeys?.[shortcutKey(event) ?? ""];
    if (!run || event.repeat) return;
    event.preventDefault();
    run(row);
  };
  return (
    <div className="grid gap-3">
      <div className="surface-card overflow-hidden">
        {loading ? (
          <div className="grid gap-px p-2" aria-busy>
            {[0, 1, 2].map((key) => (
              <Skeleton key={key} className="h-11 w-full" />
            ))}
          </div>
        ) : rows.length === 0 ? (
          <div className="px-6 py-10">{empty}</div>
        ) : (
          <div className="relative overflow-x-auto">
            <table className="w-full text-sm">
              <caption className="sr-only">{caption}</caption>
              <thead>
                <tr className="border-separator border-b">
                  {columns.map((column) => (
                    <th
                      key={column.id}
                      scope="col"
                      className={cn(
                        "h-9 px-4 font-medium text-muted-foreground text-xs",
                        column.align === "end" ? "text-right" : "text-left",
                        column.className,
                        // A column of tall cells may start at the top; its heading never does.
                        "align-middle",
                      )}
                    >
                      {column.header}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr
                    key={getRowId(row)}
                    onKeyDown={rowKeys ? (event) => pressed(event, row) : undefined}
                    className="border-separator border-b transition-colors last:border-b-0 hover:bg-surface-muted has-[:focus-visible]:bg-surface-muted"
                  >
                    {columns.map((column) => (
                      <td
                        key={column.id}
                        className={cn(
                          "h-11 px-4 py-2.5 align-middle",
                          column.align === "end" && "text-right",
                          column.className,
                        )}
                      >
                        {column.cell(row)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {footer}
    </div>
  );
}
