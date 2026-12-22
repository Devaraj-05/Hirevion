import { useTranslations } from "use-intl";
import type { Health, Indicators } from "../../interview/health";
import type { Connection } from "../../interview/speech";

const CONNECTION: Record<Connection, Health> = {
  connecting: "starting",
  reconnecting: "starting",
  connected: "ok",
  off: "problem",
};

/** What runs during the interview (PRD §32), in words: small icons with dots said nothing a
 * candidate could read. */
export function SessionList({
  indicators,
  connection,
}: {
  indicators: Indicators;
  connection: Connection;
}) {
  const t = useTranslations("interview.health");
  const rows: [key: "microphone" | "screen" | "face" | "connection", health: Health][] = [
    ["microphone", indicators.microphone],
    ["screen", indicators.screen],
    ["face", indicators.face],
    ["connection", CONNECTION[connection]],
  ];
  return (
    <section className="session-list" aria-label={t("title")}>
      <dl className="grid gap-[0.45rem]">
        {rows.map(([key, health]) => (
          <div key={key} className="side-line" data-status={health}>
            <dt>{t(key)}</dt>
            <dd className="side-state">{t(`${key}State.${health}`)}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
