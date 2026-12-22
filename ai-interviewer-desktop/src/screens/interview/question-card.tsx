import { useId } from "react";
import { useTranslations } from "use-intl";
import { type QuestionLine, questionSize } from "../../interview/question";

/**
 * The question being answered, the largest words on the screen (C8-42, owner 2026-12-18): in
 * full, never cut, and still there until the next one. A question longer than its place scrolls.
 */
export function QuestionCard({ line }: { line: QuestionLine }) {
  const t = useTranslations("interview.question");
  const id = useId();
  if (line.kind !== "question") {
    return (
      <div className="question-card">
        <p className="question-none">{t(line.kind)}</p>
      </div>
    );
  }
  return (
    <section className="question-card" aria-labelledby={id}>
      <h2 id={id} className="question-number">
        {t("number", { n: line.number })}
      </h2>
      {/* Keyed by the question, so a new one starts at its first line. */}
      <p key={line.id} className="question-text" data-size={questionSize(line.text)}>
        {line.text}
      </p>
    </section>
  );
}
