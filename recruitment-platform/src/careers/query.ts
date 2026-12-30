/** What the list can be narrowed by, as it stands in the page's address. */
export const FILTERS = ["q", "location", "department", "employment_type", "work_model"] as const;
export type Filter = (typeof FILTERS)[number];

export type SearchParams = Record<string, string | string[] | undefined>;

export function one(params: SearchParams, name: string): string {
  const value = params[name];
  return ((Array.isArray(value) ? value[0] : value) ?? "").trim();
}

/** The filters that say something, as a query for the API or for a link; nothing else gets in. */
export function filterQuery(params: SearchParams, cursor?: string | null): string {
  const query = new URLSearchParams();
  for (const name of FILTERS) {
    const value = one(params, name).slice(0, 200);
    if (value) query.set(name, value);
  }
  if (cursor) query.set("cursor", cursor);
  return query.toString();
}
