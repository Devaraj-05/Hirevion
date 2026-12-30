import type { PairingView, PhonePreviewAccess } from "../native/commands";
import type { LiveThirdEye } from "../third-eye/pairing";
import type { Notes } from "./database";
import { codeOf, failure } from "./failure";
import { qrView } from "./qr";
import { type BrowserSession, checkInterviewId } from "./session";

/** The phone step from a browser: what `src-tauri/src/app/third_eye.rs` does, call by call. */

interface PairingAnswer {
  pairing_id: string;
  status?: string;
  qr_url?: string;
  expires_at?: string | null;
  device?: { platform?: string } | null;
}

const WATCH_EVERY_MS = 5_000;

function pairingId(value: unknown): string {
  if (typeof value !== "string" || !/^[0-9a-f-]{1,64}$/i.test(value)) {
    throw failure("unexpected-response", "bad pairing id");
  }
  return value;
}

const gone = (error: unknown) => ["pairing-not-found", "not-found"].includes(codeOf(error));

/** The heartbeat's word for the third eye. */
export function heartbeatValue(mode: string, status: string | null): LiveThirdEye {
  if (mode === "off") return "not_required";
  if (status === "redeemed") return "connecting";
  if (status === "connected" || status === "disconnected") return status;
  return "not_paired";
}

export class ThirdEye {
  /** What the server last said of each interview's third eye, a waiver already applied. */
  private readonly modes = new Map<string, string>();
  private live: LiveThirdEye | null = null;

  constructor(
    private readonly session: BrowserSession,
    private readonly notes: Notes,
  ) {}

  noteMode(interviewId: string, answer: unknown): void {
    const mode = (answer as { third_eye?: unknown } | null)?.third_eye;
    if (mode === "off" || mode === "optional" || mode === "required") {
      this.modes.set(interviewId, mode);
    }
  }

  /** The heartbeat's value; null while nothing watches it. */
  current(): LiveThirdEye | null {
    return this.live;
  }

  async pair(interviewId: string, replace: boolean): Promise<PairingView> {
    const known = replace ? null : await this.known(interviewId);
    if (known) {
      try {
        const view = await this.read(interviewId, known);
        // A phone that is in place is kept. An unscanned code can't be shown again: its token was
        // never kept.
        if (!["issued", "expired", "revoked"].includes(view.status)) return view;
      } catch (error) {
        if (!gone(error)) throw error;
      }
    }
    const answer = await this.session.forInterview<PairingAnswer>(
      interviewId,
      "POST",
      "third-eye/pairings",
      { body: { interview_id: interviewId } },
    );
    if (!answer.qr_url) throw failure("unexpected-response", "pairing: no link");
    const id = pairingId(answer.pairing_id);
    await this.notes.put(`pairing:${interviewId}`, id);
    return {
      pairing_id: id,
      status: answer.status ?? "issued",
      qr: qrView(answer.qr_url),
      link: answer.qr_url,
      expires_at: answer.expires_at ?? null,
      device: null,
    };
  }

  async status(interviewId: string): Promise<PairingView> {
    return this.read(interviewId, await this.paired(interviewId));
  }

  async preview(interviewId: string): Promise<PhonePreviewAccess> {
    const id = await this.paired(interviewId);
    const { livekit_url, token, phone_identity } =
      await this.session.forInterview<PhonePreviewAccess>(
        interviewId,
        "POST",
        `third-eye/pairings/${id}/preview`,
      );
    return { livekit_url, token, phone_identity };
  }

  async placement(interviewId: string, person: number, laptop: number): Promise<null> {
    const id = await this.paired(interviewId);
    const score = (value: number) => value >= 0 && value <= 1;
    if (!score(person) || !score(laptop)) throw failure("invalid-placement");
    await this.session.forInterview(interviewId, "POST", `third-eye/pairings/${id}/placement`, {
      body: { person, laptop, confirmed: true },
    });
    return null;
  }

  /** Reads the pairing every five seconds during the interview. Returns how to stop. */
  watch(interviewId: string): () => void {
    const mode = this.modes.get(interviewId) ?? "off";
    this.live = heartbeatValue(mode, null);
    if (mode === "off") return () => undefined;
    const look = async () => {
      const id = await this.known(interviewId);
      if (!id) return;
      try {
        this.live = heartbeatValue(mode, (await this.read(interviewId, id)).status);
      } catch (error) {
        // A look that didn't work leaves what was known.
        if (gone(error)) this.live = heartbeatValue(mode, null);
      }
    };
    void look();
    const timer = setInterval(() => void look(), WATCH_EVERY_MS);
    return () => {
      clearInterval(timer);
      this.live = null;
    };
  }

  private known(interviewId: string): Promise<string | null> {
    return this.notes.get<string>(`pairing:${checkInterviewId(interviewId)}`);
  }

  private async paired(interviewId: string): Promise<string> {
    const id = await this.known(interviewId);
    if (!id) throw failure("not-paired");
    return pairingId(id);
  }

  private async read(interviewId: string, id: string): Promise<PairingView> {
    const answer = await this.session.forInterview<PairingAnswer>(
      interviewId,
      "GET",
      `third-eye/pairings/${pairingId(id)}`,
    );
    return {
      pairing_id: id,
      status: answer.status ?? "issued",
      qr: null,
      link: null,
      expires_at: answer.expires_at ?? null,
      device: answer.device?.platform ?? null,
    };
  }
}
