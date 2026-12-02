import { useId } from "react";
import { useTranslations } from "use-intl";
import { type Line, type Subtitle, subtitles } from "../../interview/transcript";

/**
 * What's being said, as subtitles (C8-14, owner 2026-12-02: "like subtitles, no more scrolling"):
 * the AI's latest turn, kept while the candidate answers so the question can be read again, and
 * the candidate's own words below it, cleared when the AI speaks next. Only the latest words show;
 * older ones roll off the front. Screen readers hear the AI's words once, when they're final.
 */
export function Subtitles({ lines }: { lines: Line[] }) {
  const t = useTranslations("interview.transcript");
  const id = useId();
  const rows = subtitles(lines);
  return (
    <section className="subtitles" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className="sr-only">
        {t("title")}
      </h2>
      {rows.interviewer ? (
        <Row speaker="interviewer" who={t("interviewer")} row={rows.interviewer} />
      ) : (
        <p className="subtitle subtitle-empty">{t("empty")}</p>
      )}
      {rows.candidate ? <Row speaker="candidate" who={t("you")} row={rows.candidate} /> : null}
      <p className="sr-only" aria-live="polite">
        {rows.interviewer?.final ? rows.interviewer.text : ""}
      </p>
    </section>
  );
}

function Row({ speaker, who, row }: { speaker: Line["speaker"]; who: string; row: Subtitle }) {
  return (
    <p className="subtitle" data-speaker={speaker} data-final={row.final}>
      <span className="subtitle-who">{who}</span>
      <span className="subtitle-text">{row.text}</span>
    </p>
  );
}
