import { useId } from "react";
import { useTranslations } from "use-intl";
import { type Line, type Subtitle, spokenTurn, subtitles } from "../../interview/transcript";

/**
 * What's being said, as live captions (C8-14, owner 2026-12-02: "like subtitles, no more
 * scrolling"): the AI's latest turn and the candidate's own words below it, cleared when the AI
 * speaks next. Only the latest words show; older ones roll off the front. The question itself is
 * pinned apart (ADR-0104). Screen readers get the AI's whole turn once, when its words are final.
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
        <p className="subtitle-empty">{t("empty")}</p>
      )}
      {rows.candidate ? <Row speaker="candidate" who={t("you")} row={rows.candidate} /> : null}
      <p className="sr-only" aria-live="polite">
        {spokenTurn(lines)}
      </p>
    </section>
  );
}

/** One voice. The interviewer's row is hidden from screen readers, which get the whole turn. */
function Row({ speaker, who, row }: { speaker: Line["speaker"]; who: string; row: Subtitle }) {
  return (
    <p
      className="subtitle"
      data-speaker={speaker}
      data-final={row.final}
      aria-hidden={speaker === "interviewer"}
    >
      <span className="subtitle-who">{who}</span>
      <span className="subtitle-text">
        <span>{row.text}</span>
      </span>
    </p>
  );
}
