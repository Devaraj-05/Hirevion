import { useTranslations } from "use-intl";
import { resultOf, runOutcome } from "../interview/coding-run";
import type { CodeRun } from "../native/commands";

/** How the code did on the question's examples: a sentence, then each example that needs a look.
 * No score and no colour alone: the words say it. */
export function ExampleResults({ run }: { run: CodeRun }) {
  const t = useTranslations("coding.run");
  const outcome = runOutcome(run);
  const values =
    outcome.kind === "all"
      ? { total: outcome.total }
      : outcome.kind === "some"
        ? { passed: outcome.passed, total: outcome.total }
        : {};
  return (
    <div className="console-results">
      <p role="status" className="font-medium">
        {t(`outcome.${outcome.kind}`, values)}
      </p>
      {outcome.kind === "stopped" && run.error ? (
        <pre className="console-output">{run.error}</pre>
      ) : null}
      {run.status === "ran" ? (
        <ul className="grid gap-2">
          {run.examples.map((one) => {
            const result = resultOf(one);
            return (
              <li key={one.name} className="grid gap-0.5">
                <p className="font-medium">
                  {one.name}: {t(one.status === "passed" ? "right" : "notRight")}
                </p>
                <dl className="console-example">
                  <dt>{t("given")}</dt>
                  <dd>
                    <code>{one.args}</code>
                  </dd>
                  <dt>{t("wanted")}</dt>
                  <dd>
                    <code>{one.expected}</code>
                  </dd>
                  <dt>{t("gave")}</dt>
                  <dd>
                    {"why" in result ? t(`why.${result.why}`) : <code>{result.text || "–"}</code>}
                  </dd>
                </dl>
              </li>
            );
          })}
        </ul>
      ) : null}
      {run.printed ? (
        <div className="grid gap-0.5">
          <p className="font-medium">{t("printed")}</p>
          <pre className="console-output">{run.printed}</pre>
        </div>
      ) : null}
    </div>
  );
}
