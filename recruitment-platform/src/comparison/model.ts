/** The comparison's logic, apart from its look: which candidates, in which order, and which rows
 * say something different. */

import { COMPARE_MOST } from "./api";

const ID = /^[0-9a-f-]{36}$/i;

/** The candidates an address names (`?c=…&c=…`), each once. */
export function chosenIn(search: { getAll(name: string): string[] }): string[] {
  return [...new Set(search.getAll("c").filter((id) => ID.test(id)))].slice(0, COMPARE_MOST);
}

/** `ids` with the one at `from` moved one place left (-1) or right (1). */
export function moved(ids: readonly string[], from: number, by: -1 | 1): string[] {
  const to = from + by;
  const next = [...ids];
  const [one] = next.splice(from, 1);
  if (one === undefined || to < 0 || to > next.length) return [...ids];
  next.splice(to, 0, one);
  return next;
}

/** Every key once with its first label, in the order they first come: the rows that line up. */
export function linedUp(lists: readonly (readonly { key: string; label: string }[])[]) {
  const seen = new Map<string, string>();
  for (const list of lists) {
    for (const { key, label } of list) if (!seen.has(key)) seen.set(key, label);
  }
  return [...seen].map(([key, label]) => ({ key, label }));
}

/** Whether a row's candidates differ; a row of free text (null) is never compared. */
export function differs(values: readonly string[] | null): boolean {
  return values !== null && new Set(values).size > 1;
}
