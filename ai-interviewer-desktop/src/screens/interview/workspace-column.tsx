import { CodeXml, NotebookPen } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslations } from "use-intl";
import type { PinnedText } from "../../interview/question";
import { PinnedQuestion } from "./pinned-question";

/**
 * The question's workspace card (C8-12; C8-14, owner 2026-12-02: shown only while a coding or
 * design question is open), beside the interviewer: while coding the AI has read the question and
 * waits for Submit; for a design question it keeps listening to the spoken answer. The question
 * stays pinned over the work, which scrolls under it (ADR-0104).
 */
export function WorkspaceColumn({
  kind,
  question,
  children,
}: {
  kind: "code" | "notes";
  question: PinnedText | null;
  children: ReactNode;
}) {
  const t = useTranslations("interview.workspace");
  const Icon = kind === "code" ? CodeXml : NotebookPen;
  return (
    <section
      className="card workspace-pane workspace-open"
      aria-label={kind === "code" ? t("label") : t("notesLabel")}
      data-kind={kind}
    >
      <header className="card-header">
        <Icon aria-hidden className="size-5 text-foreground" strokeWidth={2} />
        <h2 className="card-title">{kind === "code" ? t("title") : t("notesTitle")}</h2>
        <span className="card-pill" role="status">
          {kind === "code" ? t("waitingForCode") : t("inProgress")}
        </span>
      </header>
      <PinnedQuestion question={question} />
      <div className="workspace-scroll">{children}</div>
      <Waves />
    </section>
  );
}

/** The soft waves along the bottom of a card. */
export function Waves() {
  return (
    <svg viewBox="0 0 400 80" preserveAspectRatio="none" aria-hidden className="card-waves">
      <path d="M0 52 C 90 20, 170 70, 260 44 S 360 30, 400 40 V80 H0z" className="wave-back" />
      <path d="M0 62 C 110 40, 200 82, 300 58 S 380 52, 400 56 V80 H0z" className="wave-front" />
    </svg>
  );
}
