import { useId } from "react";
import { useTranslations } from "use-intl";
import type { PinnedText } from "../../interview/question";

/**
 * The current question in full, on screen until the next one (owner, 2026-12-18; ADR-0104). A
 * long one scrolls in its own block; it is never cut, and the live captions stay apart from it.
 */
export function PinnedQuestion({ question }: { question: PinnedText | null }) {
  const t = useTranslations("interview");
  const id = useId();
  return (
    <section className="question-pane" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className="question-label">
        {t("questionLabel")}
      </h2>
      {question ? (
        // Keyed by the question, so a new one starts at its first line.
        // biome-ignore lint/a11y/noNoninteractiveTabindex: a scrollable block needs the keyboard.
        <div key={question.id} className="question-scroll" tabIndex={0}>
          <p className="question-text">{question.text}</p>
        </div>
      ) : (
        <p className="question-empty">{t("waitingForQuestion")}</p>
      )}
    </section>
  );
}
