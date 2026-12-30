import { codeOf } from "./failure";

/**
 * The proctoring events' queue and their uploader, by the desktop's rules (contract
 * proctoring.md): numbered one by one with no gaps, kept until the server has them, sent in
 * batches, and a heartbeat every few seconds.
 */

export interface EventDraft {
  event: string;
  source: "native" | "screen" | "camera" | "audio";
  started_at: string;
  duration_ms?: number | null;
  confidence?: number;
  details?: Record<string, unknown>;
}

export interface QueuedEvent extends EventDraft {
  session: string;
  seq: number;
}

export interface EventStore {
  add(event: QueuedEvent): Promise<void>;
  /** In the order of their numbers. */
  list(session: string): Promise<QueuedEvent[]>;
  /** Drops everything up to and with `through`. */
  forget(session: string, through: number): Promise<void>;
}

export interface ProctorPolicy {
  proctor_session_id: string;
  thresholds: Record<string, { warn_after_ms?: number | null }>;
  single_display: boolean;
  heartbeat_seconds: number;
  batch_max_events: number;
  accommodations: string[];
  acked_through: number;
}

export interface SnapshotRequest {
  request_id: string;
  event_id: string;
  kind: "screen" | "camera";
}

export interface Health {
  camera: "on" | "off" | "starting";
  mic: "on" | "off" | "starting";
  screen: "capturing" | "stopped" | "starting";
  third_eye: string;
  displays: number;
}

export interface EventDeps {
  store: EventStore;
  send(events: Omit<QueuedEvent, "session">[]): Promise<{ acked_through: number }>;
  beat(
    body: Health & { seq_high: number },
  ): Promise<{ missing: number[]; snapshot_requests?: SnapshotRequest[] }>;
  health(): Health;
  onSnapshot(request: SnapshotRequest): void;
  sleep(ms: number, signal?: AbortSignal): Promise<void>;
}

export class EventUploader {
  private seq: number;
  private adding: Promise<unknown> = Promise.resolve();
  private sending: Promise<boolean> | null = null;
  private readonly stopping = new AbortController();
  /** The server takes no more events: the interview has been over for ten minutes there. */
  closed = false;

  private constructor(
    private readonly deps: EventDeps,
    private readonly policy: ProctorPolicy,
    highest: number,
  ) {
    this.seq = highest;
  }

  /** Goes on after what was queued before a reload, or after what the server has. */
  static async open(deps: EventDeps, policy: ProctorPolicy): Promise<EventUploader> {
    const session = policy.proctor_session_id;
    await deps.store.forget(session, policy.acked_through);
    const queued = await deps.store.list(session);
    const highest = Math.max(policy.acked_through, ...queued.map((one) => one.seq));
    return new EventUploader(deps, policy, highest);
  }

  run(): void {
    void this.beats(this.stopping.signal);
    void this.flush();
  }

  /** Keeps the event and sends it; resolves once it is kept. One at a time: the numbers are the
   * order they happened in. */
  append(draft: EventDraft): Promise<void> {
    const kept = this.adding.then(async () => {
      const seq = this.seq + 1;
      await this.deps.store.add({ ...draft, seq, session: this.policy.proctor_session_id });
      this.seq = seq;
    });
    this.adding = kept.catch(() => undefined);
    void this.adding.then(() => this.flush());
    return kept;
  }

  /** Sends what is queued; true when nothing is left. */
  flush(): Promise<boolean> {
    this.sending ??= this.sendAll().finally(() => {
      this.sending = null;
    });
    return this.sending;
  }

  async stop(waitMs: number): Promise<boolean> {
    this.stopping.abort();
    await this.adding;
    const until = this.deps.sleep(waitMs).then(() => false);
    const sent = (async () => {
      // A send that is under way may have started before the last event was kept.
      await this.flush();
      return this.flush();
    })();
    return Promise.race([sent, until]);
  }

  private async sendAll(): Promise<boolean> {
    const session = this.policy.proctor_session_id;
    for (;;) {
      const queued = await this.deps.store.list(session);
      if (queued.length === 0 || this.closed) return queued.length === 0;
      const batch = queued
        .slice(0, Math.max(1, this.policy.batch_max_events))
        .map(({ session: _session, ...event }) => event);
      try {
        const { acked_through } = await this.deps.send(batch);
        const first = batch[0]?.seq ?? 0;
        await this.deps.store.forget(session, acked_through);
        // Nothing moved: an earlier number is missing there. The next beat says which.
        if (acked_through < first) return false;
      } catch (error) {
        if (codeOf(error) === "proctor-session-closed") this.closed = true;
        return false;
      }
    }
  }

  private async beats(signal: AbortSignal): Promise<void> {
    let over = false;
    while (!signal.aborted && !this.closed) {
      try {
        if (!over) {
          const answer = await this.deps.beat({ ...this.deps.health(), seq_high: this.seq });
          for (const request of answer.snapshot_requests ?? []) this.deps.onSnapshot(request);
        }
      } catch (error) {
        // The interview has ended at the server. It wants no more beats, but it still takes the
        // events: the last ones say how long what was going on had lasted.
        over = codeOf(error) === "proctor-session-closed";
      }
      void this.flush();
      await this.deps.sleep(this.policy.heartbeat_seconds * 1000, signal).catch(() => undefined);
    }
  }
}

/** For tests: the page's own is `databaseEvents`. */
export function memoryEvents(): EventStore {
  let kept: QueuedEvent[] = [];
  return {
    async add(event) {
      kept.push(event);
      kept.sort((a, b) => a.seq - b.seq);
    },
    list: async (session) => kept.filter((one) => one.session === session),
    async forget(session, through) {
      kept = kept.filter((one) => one.session !== session || one.seq > through);
    },
  };
}
