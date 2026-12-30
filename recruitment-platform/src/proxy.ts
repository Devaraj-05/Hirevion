import { type NextRequest, NextResponse } from "next/server";
import { homeFor } from "./auth/home";
import { routeFor } from "./auth/manifest";
import { HOME_PATH, loginPath } from "./auth/next-path";
import { can } from "./auth/permissions";
import { PATH_HEADER, resolveSession } from "./auth/session";
import { hostConfig, hostKind, internalPath } from "./hosts";
import { buildCsp, newNonce, SECURITY_HEADERS } from "./security/csp";
import { interviewPage, isInterviewPage } from "./security/interview-page";

const FORBIDDEN_PAGE = "/recruiter/forbidden";

/** Where signed storage links point in the local stack (Caddy's `storage.` site). */
const LOCAL_STORAGE_ORIGIN = "https://storage.hirevion.localhost";

/**
 * The storage origin the recruiter app may show pictures from (the evidence, ADR-0048): a
 * deployment sets `HV_STORAGE_PUBLIC_ORIGIN`; only development falls back to the local one. The
 * candidate portal never shows stored pictures, so it gets none.
 */
function storageOriginFor(kind: string, dev: boolean): string | undefined {
  if (kind !== "recruiter") return undefined;
  return process.env.HV_STORAGE_PUBLIC_ORIGIN ?? (dev ? LOCAL_STORAGE_ORIGIN : undefined);
}

/**
 * Runs before every page request:
 * - sends each host to its own route tree;
 * - answers early for guarded recruiter pages: anonymous visitors go to sign in, and a session
 *   without the route's permission gets the Forbidden page with 403. The pages check again
 *   themselves, so this is never the only check;
 * - sets the CSP (with a fresh nonce Next applies to its scripts) and the other security headers.
 */
export async function proxy(request: NextRequest): Promise<NextResponse> {
  const kind = hostKind(request.headers.get("host"), hostConfig());
  if (kind === "unknown") {
    return new NextResponse(null, { status: 421 });
  }
  if (kind === "portal" && isInterviewPage(request.nextUrl.pathname)) {
    return interviewPage(request);
  }

  const nonce = newNonce();
  const dev = process.env.NODE_ENV === "development";
  const csp = buildCsp(nonce, dev, storageOriginFor(kind, dev));
  const { pathname, search } = request.nextUrl;

  let target = `${internalPath(kind, pathname)}${search}`;
  let status = 200;
  const decoded = decodePath(pathname);
  const route = kind === "recruiter" ? routeFor(decoded) : undefined;
  if (route) {
    const cookies = Object.fromEntries(
      request.cookies.getAll().map((cookie) => [cookie.name, cookie.value]),
    );
    const session = await resolveSession(cookies, process.env);
    if (!session) {
      const login = browserUrl(request, loginPath(`${pathname}${search}`));
      return secure(NextResponse.redirect(login, 307), csp);
    }
    if (!can(session, route.permission)) {
      // Signing in lands on Jobs; a role without it starts on its own first page. Only the
      // landing itself moves: a job's own page is refused like any other.
      const home = decoded === HOME_PATH ? homeFor(session) : HOME_PATH;
      if (home !== HOME_PATH) {
        return secure(NextResponse.redirect(browserUrl(request, home), 307), csp);
      }
      target = FORBIDDEN_PAGE;
      status = 403;
    }
  }

  const forwarded = new Headers(request.headers);
  forwarded.set("x-nonce", nonce);
  forwarded.set("content-security-policy", csp);
  forwarded.set(PATH_HEADER, `${pathname}${search}`);

  // Built from request.url so the rewrite keeps the request's own origin; a different origin
  // would make Next proxy the request over the network instead of rendering it in-process.
  const url = new URL(target, request.url);
  return secure(NextResponse.rewrite(url, { status, request: { headers: forwarded } }), csp);
}

/**
 * A URL on the host the browser asked for. request.url carries Next's own fallback host instead;
 * the Host header is safe to use because hostKind has already matched it against the allow-list.
 */
function browserUrl(request: NextRequest, path: string): URL {
  const host = request.headers.get("host") ?? request.nextUrl.host;
  const forwarded = request.headers.get("x-forwarded-proto");
  const protocol =
    forwarded === "https" || forwarded === "http" ? `${forwarded}:` : request.nextUrl.protocol;
  return new URL(path, `${protocol}//${host}`);
}

function secure(response: NextResponse, csp: string): NextResponse {
  response.headers.set("Content-Security-Policy", csp);
  for (const [name, value] of Object.entries(SECURITY_HEADERS)) {
    response.headers.set(name, value);
  }
  return response;
}

/** Matches the path the router will serve: "/%6Aobs" is "/jobs". */
function decodePath(pathname: string): string {
  try {
    return decodeURIComponent(pathname);
  } catch {
    return pathname;
  }
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|api/|favicon.ico|robots.txt).*)"],
};
