import { Label, NativeSelect } from "@hirevion/ui";
import { useId, useState } from "react";
import { useTranslations } from "use-intl";
import { type Briefing, commands, isCommandError } from "../../native/commands";
import { Notice, Spinner } from "../../ui/kit";

/**
 * The language the interview is held in, where the recruiter lets the candidate choose it
 * (ADR-0161). It comes before the terms, because they are read in that language. Nothing shows
 * when the recruiter has set it: the page is then simply in that language.
 */
export function LanguageChoice({
  interviewId,
  briefing,
  onChosen,
  onError,
}: {
  interviewId: string;
  briefing: Briefing;
  /** The briefing in the language they chose. */
  onChosen: (briefing: Briefing) => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("prepare.language");
  const id = useId();
  const [working, setWorking] = useState(false);
  const [failed, setFailed] = useState<"failed" | "fixed" | null>(null);
  const choices = briefing.language_choices ?? [];
  if (choices.length < 2 || !briefing.language) return null;

  async function choose(code: string) {
    if (working) return; // not disabled meanwhile: that would take the keyboard's place away
    setWorking(true);
    setFailed(null);
    try {
      onChosen(await commands.chooseLanguage(interviewId, code));
    } catch (failure) {
      onError(failure);
      const fixed = ["language-fixed", "interview-started"];
      setFailed(isCommandError(failure) && fixed.includes(failure.code) ? "fixed" : "failed");
    } finally {
      setWorking(false);
    }
  }

  return (
    <section className="grid gap-1.5">
      <Label htmlFor={id} className="font-semibold text-base">
        {t("title")}
      </Label>
      <p id={`${id}-lead`} className="max-w-[68ch] text-muted-foreground">
        {t("lead")}
      </p>
      <div className="mt-1 flex items-center gap-3">
        {/* Each language by its own name, so that who reads only that one finds it. */}
        <NativeSelect
          id={id}
          className="w-56 rounded-[4px] border-input"
          aria-describedby={`${id}-lead`}
          value={briefing.language.code}
          aria-busy={working}
          onChange={(event) => void choose(event.target.value)}
          options={choices.map((one) => ({ value: one.code, label: one.own_name }))}
        />
        {working ? <Spinner /> : null}
      </div>
      {failed ? (
        <Notice role="alert" tone="danger">
          {t(failed)}
        </Notice>
      ) : null}
    </section>
  );
}
