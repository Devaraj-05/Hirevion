import type { InterviewSummary, Organization, Profile, SignInResult } from "../native/commands";
import type { ApiClient, Call } from "./api";
import { ApiFailure, failure } from "./failure";

/**
 * Signing in from a browser, and the tokens (ADR-0164). The refresh token never reaches this code:
 * the server keeps it in an HttpOnly cookie. The access token and the interviews' session tokens
 * are held in memory here, last minutes, and are worth nothing without the device key.
 */

const AUTH = "candidate-auth/browser";
/** A token that ends sooner than this is renewed first. */
const RENEW_BEFORE_MS = 30_000;

interface Tokens {
  access_token: string;
  expires_in: number;
}
type SignedIn = { status: "ok" } & Tokens & Profile;
interface CodeAsked {
  status: "otp_required";
  challenge_id: string;
  sent_to: string;
}

/** Interview ids are UUIDs; anything else never reaches a URL. */
export function checkInterviewId(id: unknown): string {
  if (typeof id !== "string" || !/^[0-9a-f-]{1,64}$/i.test(id)) throw failure("invalid-interview");
  return id;
}

/** The logo comes from the page's own origin, which passes on the logos' public route. */
function withLogo(organization: Organization, origin: string): Organization {
  const url = organization.brand?.logo_url;
  if (!url) return organization;
  const { pathname } = new URL(url, origin);
  return pathname.startsWith("/api/v1/branding/logos/")
    ? { ...organization, logo_data: pathname }
    : organization;
}

export class BrowserSession {
  private access: { token: string; until: number } | null = null;
  private renewing: Promise<string> | null = null;
  private readonly interviewTokens = new Map<string, Promise<string>>();

  constructor(
    readonly api: ApiClient,
    private readonly about: { name: string; os: string },
    private readonly origin: string,
  ) {}

  async signIn(email: string, password: string): Promise<SignInResult> {
    this.forget();
    return this.signedIn(
      await this.api.send<SignedIn | CodeAsked>("POST", `${AUTH}/login`, {
        body: { email, password, browser: this.about },
        cookies: true,
      }),
    );
  }

  async verifyCode(challengeId: string, code: string): Promise<SignInResult> {
    return this.signedIn(
      await this.api.send<SignedIn>("POST", `${AUTH}/otp/verify`, {
        body: { challenge_id: challengeId, code },
        cookies: true,
      }),
    );
  }

  async resendCode(challengeId: string): Promise<null> {
    await this.api.send("POST", `${AUTH}/otp/resend`, {
      body: { challenge_id: challengeId },
      cookies: true,
    });
    return null;
  }

  async signOut(): Promise<null> {
    try {
      const token = await this.accessToken();
      await this.api.send("POST", `${AUTH}/logout`, { token, cookies: true });
    } finally {
      this.forget();
    }
    return null;
  }

  async profile(): Promise<Profile> {
    const me = await this.asCandidate<Profile>("GET", "candidate-auth/me");
    return this.shown(me);
  }

  /** A call with the interview's own token; one that ran out is asked for again, once. */
  async forInterview<T>(
    interviewId: string,
    method: string,
    path: string,
    call: Omit<Call, "token" | "cookies"> = {},
  ): Promise<T> {
    checkInterviewId(interviewId);
    for (let attempt = 0; ; attempt += 1) {
      const token = await this.interviewToken(interviewId);
      try {
        return await this.api.send<T>(method, path, { ...call, token });
      } catch (error) {
        if (attempt > 0 || !(error instanceof ApiFailure) || !error.is("token-invalid"))
          throw error;
        this.interviewTokens.delete(interviewId);
      }
    }
  }

  private interviewToken(interviewId: string): Promise<string> {
    const known = this.interviewTokens.get(interviewId);
    if (known) return known;
    const asked = this.asCandidate<{ session_token: string }>(
      "POST",
      `candidate-auth/interviews/${interviewId}/session-token`,
    ).then((answer) => answer.session_token);
    this.interviewTokens.set(interviewId, asked);
    asked.catch(() => this.interviewTokens.delete(interviewId));
    return asked;
  }

  private async asCandidate<T>(method: string, path: string): Promise<T> {
    const token = await this.accessToken();
    try {
      return await this.api.send<T>(method, path, { token });
    } catch (error) {
      if (!(error instanceof ApiFailure) || !error.is("token-invalid")) throw error;
      this.access = null;
      return this.api.send<T>(method, path, { token: await this.accessToken() });
    }
  }

  private async accessToken(): Promise<string> {
    if (this.access && this.access.until - RENEW_BEFORE_MS > this.api.nowMs()) {
      return this.access.token;
    }
    if (!this.api.signedInBefore()) throw failure("signed-out");
    // Every refresh token is good once: two calls that need a new one share the renewal.
    this.renewing ??= this.renew().finally(() => {
      this.renewing = null;
    });
    return this.renewing;
  }

  private async renew(): Promise<string> {
    // `keepalive`: a page reloaded now still gets the next cookie, instead of keeping a token
    // that has just been spent.
    const fresh = await this.api.send<Tokens>("POST", `${AUTH}/refresh`, {
      cookies: true,
      keepalive: true,
    });
    return this.keep(fresh);
  }

  private keep(tokens: Tokens): string {
    this.access = {
      token: tokens.access_token,
      until: this.api.nowMs() + tokens.expires_in * 1000,
    };
    return tokens.access_token;
  }

  private signedIn(answer: SignedIn | CodeAsked): SignInResult {
    if (answer.status === "otp_required") {
      return {
        status: "code_required",
        challenge_id: answer.challenge_id,
        sent_to: answer.sent_to,
      };
    }
    this.keep(answer);
    return { status: "ok", ...this.shown(answer) };
  }

  /** Only what the screens show: a token never gets into the page's state. */
  private shown(answer: Profile): Profile {
    const interviews: InterviewSummary[] = answer.interviews;
    return {
      candidate: answer.candidate,
      organization: withLogo(answer.organization, this.origin),
      interviews,
    };
  }

  private forget(): void {
    this.access = null;
    this.interviewTokens.clear();
  }
}
