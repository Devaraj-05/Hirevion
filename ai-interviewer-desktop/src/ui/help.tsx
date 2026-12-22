import { Dialog, DialogContent } from "@hirevion/ui";
import { type ReactNode, useState } from "react";
import { useTranslations } from "use-intl";
import type { SupportContact } from "../checks/app-list";
import { Icon } from "./icons";
import { Button } from "./kit";

const FACTS = ["voice", "pace", "code", "attempt", "people"] as const;

/** What the interview is like, in five plain facts (C8-43): the invitation doesn't say them, and a
 * candidate who knows what is coming answers better. */
export function Expectations({ className }: { className?: string }) {
  const t = useTranslations("expect");
  return (
    <dl className={`grid gap-3.5 ${className ?? ""}`}>
      {FACTS.map((fact) => (
        <div key={fact} className="grid gap-0.5">
          <dt className="font-semibold text-[0.95rem]">{t(`${fact}.title`)}</dt>
          <dd className="max-w-[62ch] text-[0.95rem] text-muted-foreground">{t(`${fact}.body`)}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Who to write to: the hiring company's own support address, never guessed. */
export function SupportLine({ support }: { support: SupportContact | null }) {
  const t = useTranslations("help");
  if (!support) return <>{t("noContact")}</>;
  return (
    <>
      {t("contact", { company: support.company })}{" "}
      <span className="select-all break-all font-medium text-foreground">{support.email}</span>
    </>
  );
}

/**
 * Help on every screen (C8-43): what to do now, then who to write to. The app opens no mail
 * program or browser (nothing but the interview may be open), so the address is there to copy.
 */
export function HelpButton({
  support,
  interview = false,
  compact = false,
}: {
  support: SupportContact | null;
  /** During the interview: the help is about talking to the interviewer. */
  interview?: boolean;
  compact?: boolean;
}) {
  const t = useTranslations("help");
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="quiet" className="gap-1.5 px-2.5" onClick={() => setOpen(true)}>
        <Icon name="Help" />
        <span className={compact ? "max-lg:sr-only" : undefined}>{t("open")}</span>
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          title={t("title")}
          closeLabel={t("close")}
          footer={<Button onClick={() => setOpen(false)}>{t("close")}</Button>}
        >
          <div className="grid gap-4 text-[0.95rem]">
            {(interview
              ? (["repeat", "think", "drop"] as const)
              : (["stuck", "adjust"] as const)
            ).map((topic) => (
              <Topic key={topic} title={t(`${topic}.title`)}>
                {t(`${topic}.body`)}
              </Topic>
            ))}
            <Topic title={t("contactTitle")}>
              <SupportLine support={support} />
            </Topic>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

function Topic({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid gap-0.5">
      <h3 className="font-semibold">{title}</h3>
      <p className="text-muted-foreground">{children}</p>
    </section>
  );
}
