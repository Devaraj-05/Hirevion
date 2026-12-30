import { useState } from "react";
import { I18nProvider, interviewLocale } from "../i18n/i18n";
import type {
  Briefing,
  ConsentBody,
  InterviewLanguage,
  InterviewSummary,
  Profile,
} from "../native/commands";
import { PrepareScreen } from "../screens/prepare";
import { Shell } from "../screens/shell";
import notice from "./gallery-notice.json";

/** The page before the interview (`#/gallery?state=prepare`), on a stand-in for the Rust side: the
 * notice is the server's own text for the built-in settings, saved when it last changed. */
const LANGUAGES: InterviewLanguage[] = [
  { code: "en", name: "English", own_name: "English" },
  { code: "hi", name: "Hindi", own_name: "हिन्दी" },
];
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
/** Kept between renders: the page reads its briefing again when this changes. */
const nothing = () => undefined;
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

/** In `code`'s language as far as the app's own words go: the notice stays the saved English. */
function briefingIn(code: string | undefined): Briefing {
  const language = LANGUAGES.find((one) => one.code === code) ?? LANGUAGES[0];
  return { ...BRIEFING, ...(language ? { language } : {}), language_choices: LANGUAGES };
}

function standIn(first: string | undefined) {
  const host = window as unknown as { __TAURI_INTERNALS__?: unknown };
  host.__TAURI_INTERNALS__ ??= {
    invoke: async (
      _command: string,
      args?: { action?: string; body?: Partial<ConsentBody> & { language?: string } },
    ) => {
      if (args?.action === "briefing") return briefingIn(first);
      if (args?.action === "briefing_language") return briefingIn(args.body?.language);
      if (args?.action === "consents") return { id: "consent", complete: true, missing: [] };
      return null;
    },
    transformCallback: () => 0,
  };
}

/** `&language=hi` opens it as an interview in Hindi; the page's own choice changes it too. */
export function PrepareGallery({ profile }: { profile: Profile }) {
  const [spoken, setSpoken] = useState<string | null>(null);
  const asked = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("language");
  standIn(asked ?? undefined);
  const support = { company: "Acme Talent", email: "talent@acme.example" };
  return (
    <I18nProvider locale={interviewLocale(spoken, "en-US")}>
      <Shell profile={profile} support={support}>
        <PrepareScreen
          interviewId="gallery"
          summary={SUMMARY}
          support={support}
          onLanguage={setSpoken}
          onStarted={() => undefined}
          onBack={() => undefined}
          onError={nothing}
        />
      </Shell>
    </I18nProvider>
  );
}
