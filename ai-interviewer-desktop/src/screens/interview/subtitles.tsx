import { useId } from "react";
import { useTranslations } from "use-intl";
import { type Line, latestCaption, type Subtitle, subtitles } from "../../interview/transcript";

/**
 * What's being said, as captions (C8-14, owner 2026-12-02: "like subtitles, no more scrolling"):
 * the AI's latest turn and, below it, the candidate's own words, cleared when the AI speaks next.
 * Each has two lines that always show the newest words; older ones roll off the top. They sit
 * under the pinned question (C8-42), smaller, in a place that never changes size.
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
    </section>
  );
}

function Row({ speaker, who, row }: { speaker: Line["speaker"]; who: string; row: Subtitle }) {
  return (
    <p className="subtitle" data-speaker={speaker} data-final={row.final}>
      <span className="subtitle-who">{who}</span>{" "}
      <span className="subtitle-text">
        <span>{row.text}</span>
      </span>
    </p>
  );
}

/** How much of the last words the one-line caption keeps; what doesn't fit rolls off the front. */
const LINE_MAX = 200;

/**
 * The newest words on one line, in the bar over a coding question (C8-42). Sighted reading only:
 * the stage tells screen readers the AI's words.
 */
export function CaptionLine({ lines }: { lines: Line[] }) {
  const t = useTranslations("interview.transcript");
  const latest = latestCaption(lines, LINE_MAX);
  if (!latest) return null;
  return (
    <p className="caption-line" data-speaker={latest.speaker} aria-hidden>
      <span className="subtitle-who">
        {t(latest.speaker === "interviewer" ? "interviewer" : "you")}
      </span>
      <span className="caption-line-text">
        <span>{latest.text}</span>
      </span>
    </p>
  );
}
