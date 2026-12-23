import type { NewIntegration } from "@/admin/integrations/api";

/** What each ATS asks for (ADR-0065): its sign-in, a setting of its own, and how results go back. */
export interface Vendor {
  /** One API key, a user name and password, or an OAuth client with a refresh token. */
  login: "api_key" | "user_password" | "oauth_refresh";
  /** A required setting of the vendor's own (Workday's tenant, iCIMS's customer id). */
  extra?: "tenant" | "customer_id";
  /** The setting naming the vendor user results are written as, if the vendor has one. */
  writeAs?: string;
  /** Whether results are written back by a switch (`write_back`). */
  writeBack?: boolean;
  /** Whether the base URL must be given (tenant hosts). */
  baseRequired?: boolean;
}

export const CUSTOM = "custom_rest";
export const VENDORS: Record<string, Vendor> = {
  greenhouse: { login: "api_key", writeAs: "on_behalf_of" },
  lever: { login: "api_key", writeAs: "perform_as" },
  successfactors: { login: "user_password", writeBack: true, baseRequired: true },
  oracle_recruiting: { login: "user_password", baseRequired: true },
  workday: { login: "oauth_refresh", baseRequired: true, extra: "tenant" },
  icims: { login: "user_password", extra: "customer_id" },
};
export const PROVIDERS = [...Object.keys(VENDORS), CUSTOM];

export interface IntegrationDraft {
  provider: string;
  name: string;
  baseUrl: string;
  writeAs: string;
  writeBack: boolean;
  /** The key, the user name or the OAuth client's id. */
  token: string;
  password: string;
  refresh: string;
  extra: string;
  scheme: "bearer" | "header";
  header: string;
  mapping: string;
}

/** The mapping a new custom REST integration starts from (ADR-0064); edited to fit the ATS. */
export const MAPPING_TEMPLATE = JSON.stringify(
  {
    jobs: {
      path: "/jobs",
      items: "/data",
      fields: { external_id: "/id", title: "/title", location: "/location" },
      closed_values: ["closed"],
    },
    candidates: {
      path: "/jobs/{job_id}/applications",
      items: "/data",
      fields: {
        application_external_id: "/id",
        external_id: "/candidate/id",
        name: "/candidate/name",
        email: "/candidate/email",
      },
    },
    results: {
      method: "POST",
      path: "/applications/{application_id}/results",
      fields: { score: "overall_score", status: "hiring_status" },
    },
  },
  null,
  2,
);

export const emptyDraft = (): IntegrationDraft => ({
  provider: "greenhouse",
  name: "",
  baseUrl: "",
  writeAs: "",
  writeBack: false,
  token: "",
  password: "",
  refresh: "",
  extra: "",
  scheme: "bearer",
  header: "",
  mapping: MAPPING_TEMPLATE,
});

/** The form for a connection that exists; its credentials are never sent back, so they're empty. */
export function draftFrom(row: {
  provider: string;
  name: string;
  config: Record<string, unknown>;
}): IntegrationDraft {
  const vendor = VENDORS[row.provider];
  const text = (key: string | undefined) => (key ? String(row.config[key] ?? "") : "");
  const { base_url: _base, auth, ...mapping } = row.config;
  const login = (auth ?? {}) as { scheme?: string; header?: string };
  return {
    ...emptyDraft(),
    provider: row.provider,
    name: row.name,
    baseUrl: text("base_url"),
    writeAs: text(vendor?.writeAs),
    writeBack: row.config.write_back === true,
    extra: text(vendor?.extra),
    scheme: login.scheme === "header" ? "header" : "bearer",
    header: login.header ?? "",
    mapping: vendor ? MAPPING_TEMPLATE : JSON.stringify(mapping, null, 2),
  };
}

/** The mapping's JSON, or what's wrong with it. */
export function parseMapping(text: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(text);
    return parsed !== null && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

const isHttps = (url: string) => /^https:\/\/[^\s/]+/.test(url.trim());

export type DraftProblem =
  | "name"
  | "baseUrl"
  | "extra"
  | "token"
  | "password"
  | "refresh"
  | "header"
  | "mapping";

/** Whether any credential was typed. */
export const givesSecrets = (draft: IntegrationDraft) =>
  draft.token !== "" || draft.password !== "" || draft.refresh !== "";

/** The fields that need another look. Credentials may stay empty for a connection that has them
 * (`stored`): then the stored ones stay. */
export function draftProblems(draft: IntegrationDraft, stored: boolean): DraftProblem[] {
  const vendor = VENDORS[draft.provider];
  const secrets = !stored || givesSecrets(draft);
  const problems: (DraftProblem | false | undefined)[] = [
    draft.name.trim() === "" && "name",
    (!vendor || vendor.baseRequired || draft.baseUrl.trim() !== "") &&
      !isHttps(draft.baseUrl) &&
      "baseUrl",
    vendor?.extra && draft.extra.trim() === "" && "extra",
    secrets && draft.token.trim() === "" && "token",
    secrets && vendor && vendor.login !== "api_key" && draft.password === "" && "password",
    secrets && vendor?.login === "oauth_refresh" && draft.refresh.trim() === "" && "refresh",
    !vendor && draft.scheme === "header" && draft.header.trim() === "" && "header",
    !vendor && parseMapping(draft.mapping) === null && "mapping",
  ];
  return problems.filter((one): one is DraftProblem => Boolean(one));
}

/** The request a form makes. `current` is the settings a connection has now: those the form
 * doesn't show (Workday's renamed resources) stay as they are. */
export function integrationBody(
  draft: IntegrationDraft,
  current: Record<string, unknown> = {},
): NewIntegration {
  const vendor = VENDORS[draft.provider];
  const base = draft.baseUrl.trim();
  const shown = ["base_url", "write_back", vendor?.writeAs, vendor?.extra];
  const kept = Object.fromEntries(Object.entries(current).filter(([key]) => !shown.includes(key)));
  const config: Record<string, unknown> = vendor
    ? {
        ...kept,
        ...(base ? { base_url: base } : {}),
        ...(vendor.writeAs && draft.writeAs.trim()
          ? { [vendor.writeAs]: draft.writeAs.trim() }
          : {}),
        ...(vendor.writeBack ? { write_back: draft.writeBack } : {}),
        ...(vendor.extra ? { [vendor.extra]: draft.extra.trim() } : {}),
      }
    : {
        ...(parseMapping(draft.mapping) ?? {}),
        base_url: base,
        auth:
          draft.scheme === "bearer"
            ? { scheme: draft.scheme }
            : { scheme: draft.scheme, header: draft.header.trim() },
      };
  const secrets: Record<string, string> = !vendor
    ? { token: draft.token }
    : vendor.login === "api_key"
      ? { api_key: draft.token }
      : vendor.login === "oauth_refresh"
        ? {
            client_id: draft.token,
            client_secret: draft.password,
            refresh_token: draft.refresh,
          }
        : { username: draft.token, password: draft.password };
  return { provider: draft.provider, name: draft.name.trim(), config, secrets };
}
