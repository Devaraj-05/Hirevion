import { cn, Skeleton } from "@hirevion/ui";
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";
import type { KeyboardEvent, ReactNode } from "react";
import { shortcutKey } from "@/shortcuts/keys";

export interface GroupedColumn<T> {
  id: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  /** Numbers and row actions sit at the end. */
  align?: "start" | "end";
  className?: string;
  /** The list can be sorted by this column, which runs this way when it is: the one way round
   * that answers a question (most first, newest first, A to Z). */
  sort?: "asc" | "desc";
}

const ARIA_SORT = { asc: "ascending", desc: "descending" } as const;

/** A heading that sorts: its name and an arrow, filled in while the list is sorted by it. */
function SortHeading({
  column,
  sorted,
  onSort,
}: {
  column: Pick<GroupedColumn<never>, "id" | "header" | "align" | "sort">;
  sorted: boolean;
  onSort: (id: string) => void;
}) {
  const Arrow = sorted ? (column.sort === "asc" ? ArrowUp : ArrowDown) : ChevronsUpDown;
  return (
    <button
      type="button"
      onClick={() => onSort(column.id)}
      className={cn(
        "-mx-1.5 inline-flex h-7 items-center gap-1 rounded-md px-1.5 transition-colors hover:bg-surface-muted hover:text-foreground",
        sorted && "text-foreground",
      )}
    >
      {column.header}
      <Arrow className={cn("size-3.5 shrink-0", !sorted && "opacity-60")} aria-hidden />
    </button>
  );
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
  sorted,
  onSort,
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
  /** The column the list is sorted by; none while it is in the order of the page. */
  sorted?: string | undefined;
  /** A sortable column's heading was chosen, the sorted one's too. */
  onSort?: (id: string) => void;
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
                      aria-sort={
                        column.sort
                          ? sorted === column.id
                            ? ARIA_SORT[column.sort]
                            : "none"
                          : undefined
                      }
                      className={cn(
                        "h-9 px-4 font-medium text-muted-foreground text-xs",
                        column.align === "end" ? "text-right" : "text-left",
                        column.className,
                        // A column of tall cells may start at the top; its heading never does.
                        "align-middle",
                      )}
                    >
                      {column.sort && onSort ? (
                        <SortHeading
                          column={column}
                          sorted={sorted === column.id}
                          onSort={onSort}
                        />
                      ) : (
                        column.header
                      )}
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
