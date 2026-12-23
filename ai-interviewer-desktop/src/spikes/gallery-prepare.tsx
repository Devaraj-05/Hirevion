import type { Briefing, ConsentBody, InterviewSummary, Profile } from "../native/commands";
import { PrepareScreen } from "../screens/prepare";
import { Shell } from "../screens/shell";
import notice from "./gallery-notice.json";

/** The page before the interview (`#/gallery?state=prepare`), on a stand-in for the Rust side: the
 * notice is the server's own text for the built-in settings, saved when it last changed. */
const BRIEFING: Briefing = {
  instructions: [
    "Find a quiet, well-lit room and close unnecessary applications.",
    "Keep your camera and microphone on, and your face visible, throughout.",
  ],
  mandatory_checks: ["camera", "microphone", "network"],
  notice: notice as Briefing["notice"],
  accommodations: { requested: [], approved: [] },
  kept_days: { recordings: 90, report: 365 },
  third_eye: "optional",
  app_rules: null,
};
const SUMMARY: InterviewSummary = {
  id: "gallery",
  job_title: "Backend Engineer",
  status: "invited",
  starts_at: "2026-12-23T04:00:00Z",
  expires_at: "2026-12-26T12:00:00Z",
  duration_minutes: 45,
  third_eye: "optional",
  proctoring_level: "standard",
  coding: true,
  attempt: "available",
  reconnect_until: null,
};

function standIn() {
  const host = window as unknown as { __TAURI_INTERNALS__?: unknown };
  host.__TAURI_INTERNALS__ ??= {
    invoke: async (_command: string, args?: { action?: string; body?: ConsentBody }) => {
      if (args?.action === "briefing") return BRIEFING;
      if (args?.action === "consents") return { id: "consent", complete: true, missing: [] };
      return null;
    },
    transformCallback: () => 0,
  };
}

export function PrepareGallery({ profile }: { profile: Profile }) {
  standIn();
  const support = { company: "Acme Talent", email: "talent@acme.example" };
  return (
    <Shell profile={profile} support={support}>
      <PrepareScreen
        interviewId="gallery"
        summary={SUMMARY}
        support={support}
        onStarted={() => undefined}
        onBack={() => undefined}
        onError={() => undefined}
      />
    </Shell>
  );
}
