import type { components } from "@hirevion/api-client";
import { headers } from "next/headers";
import { cache } from "react";
import { hostConfig, hostKind } from "@/hosts";

/**
 * What the careers pages read from the API (ADR-0151). Anyone may read them, so no cookie goes
 * along. The visitor's address does: the API limits how much one address may ask, and would
 * otherwise count every visitor as this server.
 */

export type CareersPage = components["schemas"]["CareersPageResponse"];
export type CareersJob = components["schemas"]["CareersJobResponse"];
export type CareersOrganization = components["schemas"]["CareersOrganization"];
export type CareersSitemap = components["schemas"]["CareersSitemap"];
export type Confirmation = components["schemas"]["ConfirmationResponse"];

/** `missing`: there is no such thing; `failed`: it couldn't be asked. */
export type Answer<T> = { ok: true; data: T } | { ok: false; reason: "missing" | "failed" };

const DEFAULT_API = "http://127.0.0.1:8000";
const TIMEOUT_MS = 5_000;
/** The API's words for "no such thing": unknown, gone, or an address it can't read. */
const MISSING = [404, 410, 422];

export async function careersGet<T>(
  path: string,
  visitor: string | null,
  env: Record<string, string | undefined> = process.env,
  fetcher: typeof fetch = fetch,
): Promise<Answer<T>> {
  try {
    const response = await fetcher(
      `${env.HV_API_INTERNAL_URL ?? DEFAULT_API}/api/v1/careers/${path}`,
      {
        headers: {
          accept: "application/json",
          ...(visitor ? { "x-forwarded-for": visitor } : {}),
        },
        cache: "no-store",
        signal: AbortSignal.timeout(TIMEOUT_MS),
      },
    );
    if (response.ok) return { ok: true, data: (await response.json()) as T };
    return { ok: false, reason: MISSING.includes(response.status) ? "missing" : "failed" };
  } catch {
    return { ok: false, reason: "failed" };
  }
}

async function visitor(): Promise<string | null> {
  return (await headers()).get("x-forwarded-for");
}

const part = encodeURIComponent;

export const getCareersPage = cache(
  async (slug: string, query: string): Promise<Answer<CareersPage>> =>
    careersGet(`${part(slug)}${query ? `?${query}` : ""}`, await visitor()),
);

/** One job. Cached for the request: its ticket is made anew each time it is asked for. */
export const getCareersJob = cache(
  async (slug: string, id: string, locale: string): Promise<Answer<CareersJob>> =>
    careersGet(`${part(slug)}/jobs/${part(id)}?locale=${part(locale)}`, await visitor()),
);

export async function getCareersSitemap(slug: string): Promise<Answer<CareersSitemap>> {
  return careersGet(`${part(slug)}/sitemap`, await visitor());
}

export const getConfirmation = cache(
  async (token: string): Promise<Answer<Confirmation>> =>
    careersGet(`confirmations/${part(token)}`, await visitor()),
);

/**
 * The address the visitor used, for links that must be whole (canonical, sitemap, structured
 * data). Only a host this app serves to candidates is repeated.
 */
export async function careersOrigin(): Promise<string> {
  const asked = await headers();
  return originOf(asked.get("host"), asked.get("x-forwarded-proto"));
}

export function originOf(host: string | null, protocol: string | null): string {
  const config = hostConfig();
  const own = host && hostKind(host, config) === "portal" ? host : (config.portal[0] ?? "");
  return `${protocol === "http" ? "http" : "https"}://${own}`;
}
