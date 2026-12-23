import { z } from "@/config/zod";
import { devToolsEnabled } from "../config/environment";
import { DEV_SESSIONS } from "./dev-sessions";
import { isPermission, isRole, type Session } from "./permissions";

/**
 * Resolves the signed-in session from a request's cookies. Kept free of Next's request APIs so
 * the proxy, server components and tests share it.
 */

export const DEV_ROLE_COOKIE = "hv_dev_role";
/** The proxy forwards the requested path and query to the pages under this header. */
export const PATH_HEADER = "x-hv-path";

const DEFAULT_API = "http://127.0.0.1:8000";
/** How long each try may take. A web server that has just started can be too busy to read an
 * answer that came in time, and someone signed in must not land on "Sign in" for that. */
const TRIES_MS = [2_000, 6_000];

type Env = Record<string, string | undefined>;

const sessionSchema = z
  .object({
    user: z.object({ id: z.string(), name: z.string(), email: z.string() }),
    organization: z
      .object({
        id: z.string(),
        name: z.string(),
        display_name: z.string().optional(),
        logo_url: z.string().nullable().optional(),
      })
      .transform(({ display_name, logo_url, ...organization }) => ({
        ...organization,
        ...(display_name === undefined ? {} : { displayName: display_name }),
        ...(logo_url === undefined ? {} : { logoUrl: logo_url }),
      }))
      .nullable(),
    roles: z.array(z.string()),
    custom_roles: z.array(z.string()).default([]),
    // A permission this build doesn't know grants nothing, so it is dropped rather than refused.
    permissions: z.array(z.string()).transform((list) => list.filter(isPermission)),
    sign_in: z
      .object({
        password: z.boolean(),
        sso: z.boolean(),
        passkey: z.boolean().default(false),
        sso_only: z.boolean().default(false),
      })
      .transform(({ sso_only, ...methods }) => ({ ...methods, ssoOnly: sso_only }))
      .optional(),
  })
  .transform(({ custom_roles, sign_in, ...session }) => ({
    ...session,
    customRoles: custom_roles,
    ...(sign_in === undefined ? {} : { signIn: sign_in }),
  }));

export async function resolveSession(
  cookies: Readonly<Record<string, string>>,
  env: Env,
  fetcher: typeof fetch = fetch,
): Promise<Session | null> {
  const devRole = cookies[DEV_ROLE_COOKIE];
  if (devToolsEnabled(env) && isRole(devRole)) return DEV_SESSIONS[devRole];

  const header = Object.entries(cookies)
    .map(([name, value]) => `${name}=${value}`)
    .join("; ");
  if (!header) return null;

  // An answer is final; only silence, or an API that couldn't answer, is asked again.
  for (const timeout of TRIES_MS) {
    try {
      const response = await fetcher(
        `${env.HV_API_INTERNAL_URL ?? DEFAULT_API}/api/v1/auth/session`,
        {
          headers: { cookie: header, accept: "application/json" },
          cache: "no-store",
          signal: AbortSignal.timeout(timeout),
        },
      );
      if (response.status >= 500) continue;
      if (!response.ok) return null;
      const parsed = sessionSchema.safeParse(await response.json());
      return parsed.success ? { ...parsed.data, source: "api" } : null;
    } catch {
      // Asked again below; while the API is down, nobody is signed in.
    }
  }
  return null;
}
