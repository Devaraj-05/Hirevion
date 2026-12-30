import { type NextRequest, NextResponse } from "next/server";
import { INTERVIEW_PERMISSIONS, interviewCsp, interviewOrigins } from "./interview-csp";

/**
 * The interview in a browser (ADR-0164): static files the desktop package builds into
 * `public/interview` (`pnpm --filter @hirevion/ai-interviewer-desktop build:browser`), served on
 * the candidates' host only.
 *
 * It has headers of its own. Where every other page is kept from the camera, this one needs it;
 * and because its files are fixed when they are built, no script needs a nonce: only its own
 * files run, and nothing inline.
 */

const PATH = "/interview";
const PAGE = `${PATH}/index.html`;

export function isInterviewPage(pathname: string): boolean {
  return pathname === PATH || pathname.startsWith(`${PATH}/`);
}

/** The page or one of its files. A path without a file is Next's own 404. */
export function interviewPage(
  request: NextRequest,
  env: Record<string, string | undefined> = process.env,
): NextResponse {
  const { pathname } = request.nextUrl;
  const folder = pathname === PATH || pathname === `${PATH}/`;
  const response = folder ? NextResponse.rewrite(new URL(PAGE, request.url)) : NextResponse.next();
  const { headers } = response;
  headers.set("Content-Security-Policy", interviewCsp(interviewOrigins(env)));
  headers.set("Permissions-Policy", INTERVIEW_PERMISSIONS);
  headers.set("Referrer-Policy", "no-referrer");
  headers.set("X-Content-Type-Options", "nosniff");
  headers.set("Cross-Origin-Opener-Policy", "same-origin");
  headers.set("X-Robots-Tag", "noindex");
  return response;
}
