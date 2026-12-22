import { getCurrentWindow } from "@tauri-apps/api/window";
import { useTranslations } from "use-intl";
import { supportContact } from "../checks/app-list";
import { organizationLabel } from "../native/brand";
import type { Profile } from "../native/commands";
import { SupportLine } from "../ui/help";
import { Icon } from "../ui/icons";
import { Button, Panel, ScreenTitle } from "../ui/kit";

const NEXT = ["review", "contact", "decide"] as const;

/**
 * The interview is submitted (one attempt, C8-9): no way back into it, only out. Nothing to wait
 * for either (owner, 2026-11-21): every answer is saved as it happens, the recording uploads
 * during the interview (PRD §50), and what is left uploads in the background or at the next launch
 * (§51). It says what happens next (C8-43) and promises no dates: the app doesn't know them.
 */
export function CompletedScreen({
  profile,
  jobTitle,
}: {
  profile: Profile;
  jobTitle: string | undefined;
}) {
  const t = useTranslations("completed");
  const company = organizationLabel(profile.organization);
  return (
    <Panel className="m-auto grid w-full max-w-[40rem]" role="region" aria-labelledby="completed">
      <div className="grid gap-4 border-border border-b p-8">
        <p className="flex items-center gap-2 font-medium text-success">
          <Icon name="CheckCircle" />
          {t("submitted")}
        </p>
        <ScreenTitle
          id="completed"
          title={t("title", { name: profile.candidate.name })}
          lead={jobTitle ? t("lead", { job: jobTitle, company }) : t("leadCompany", { company })}
        />
      </div>
      <div className="grid gap-6 p-8">
        <section className="grid gap-3">
          <h2 className="font-semibold text-[1.05rem]">{t("nextTitle")}</h2>
          <ol className="grid gap-2.5">
            {NEXT.map((key, index) => (
              <li key={key} className="grid grid-cols-[1.5rem_minmax(0,1fr)]">
                <span aria-hidden className="text-muted-foreground tabular-nums">
                  {index + 1}
                </span>
                <span>{t(`next.${key}`, { company, email: profile.candidate.email })}</span>
              </li>
            ))}
          </ol>
        </section>
        <section className="grid gap-1">
          <h2 className="font-semibold text-[1.05rem]">{t("questionsTitle")}</h2>
          <p className="text-muted-foreground">
            <SupportLine support={supportContact(profile.organization)} />
          </p>
        </section>
        <Button className="w-fit" size="lg" onClick={() => void getCurrentWindow().destroy()}>
          {t("close")}
        </Button>
      </div>
    </Panel>
  );
}
