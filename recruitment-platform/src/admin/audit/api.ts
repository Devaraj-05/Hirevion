import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

export type AuditEntry = components["schemas"]["AuditEntry"];
export type ChainStatus = components["schemas"]["ChainStatus"];
export type AuditPage = { items: AuditEntry[]; next_cursor: string | null };

/** The organisation's own log, or (platform) the platform's or an organisation's. */
export type AuditScope = { kind: "organization" } | { kind: "platform"; organization?: string };

/** The filters as the API names them; empty values are left out. */
export type AuditQuery = {
  action?: string | undefined;
  actor?: string | undefined;
  resourceType?: string | undefined;
  resourceId?: string | undefined;
  from?: string | undefined;
  to?: string | undefined;
};

export const auditKeys = {
  list: (scope: AuditScope, query: AuditQuery) => ["audit-logs", scope, query] as const,
  verify: (scope: AuditScope) => ["audit-logs", "verify", scope] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

function cleaned(query: Record<string, string | undefined>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(query).filter((entry): entry is [string, string] => Boolean(entry[1])),
  );
}

export async function listAuditLogs(
  scope: AuditScope,
  query: AuditQuery,
  cursor: string | null,
): Promise<AuditPage> {
  const common = { ...cleaned(query), ...(cursor ? { cursor } : {}), limit: 50 };
  if (scope.kind === "organization") {
    return required(
      (await apiClient().GET("/api/v1/audit-logs", { params: { query: common } })).data,
    );
  }
  return required(
    (
      await apiClient().GET("/api/v1/platform/audit-logs", {
        params: { query: { ...common, ...cleaned({ organization: scope.organization }) } },
      })
    ).data,
  );
}

export async function verifyAuditLogs(scope: AuditScope): Promise<ChainStatus> {
  if (scope.kind === "organization") {
    return required((await apiClient().GET("/api/v1/audit-logs/verify")).data);
  }
  return required(
    (
      await apiClient().GET("/api/v1/platform/audit-logs/verify", {
        params: { query: cleaned({ organization: scope.organization }) },
      })
    ).data,
  );
}

/** The CSV download under the filters (a plain link: the gateway sends /api/* to the backend
 * with the session cookie). */
export function exportHref(scope: AuditScope, query: AuditQuery): string {
  const params = new URLSearchParams(
    cleaned({
      ...query,
      organization: scope.kind === "platform" ? scope.organization : undefined,
    }),
  );
  const base = scope.kind === "organization" ? "/api/v1/audit-logs" : "/api/v1/platform/audit-logs";
  return `${base}/export?${params.toString()}`;
}
