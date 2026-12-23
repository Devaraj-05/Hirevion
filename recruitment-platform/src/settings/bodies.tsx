import { AdminDevNotice } from "@/admin/dev-notice";
import { EmailTexts } from "@/messages/email-texts";
import type { PageBodyProps } from "@/page/bodies";
import { CandidateFeedbackSettings } from "./candidate-feedback-settings";
import { InterviewSettings } from "./interview-settings";
import { ScoringAgreement } from "./scoring-agreement";

/** The settings pages' bodies (C9). Development sessions have no account behind them, so they
 * see the notice instead. */

export async function InterviewSettingsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <InterviewSettings />;
}

export async function CandidateFeedbackSettingsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <CandidateFeedbackSettings />;
}

export async function EmailTextsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <EmailTexts />;
}

export async function ScoringSettingsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <ScoringAgreement />;
}
