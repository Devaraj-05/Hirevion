import { Dialog, DialogContent } from "@hirevion/ui";
import { type ReactNode, useState } from "react";
import { useTranslations } from "use-intl";
import type { SupportContact } from "../checks/app-list";
import { AskForm, Conversation } from "../help/person";
import { ProblemForm, ProblemText } from "../help/problem-form";
import { type LiveHelp, useLiveHelp } from "../help/provider";
import { Icon } from "./icons";
import { Button, Notice, TextButton } from "./kit";

const FACTS = ["voice", "pace", "code", "attempt", "people"] as const;

/** What the interview is like, in five plain facts (C8-43): the invitation doesn't say them, and a
 * candidate who knows what is coming answers better. */
export function Expectations({ className }: { className?: string }) {
  const t = useTranslations("expect");
  return (
    <dl className={`grid gap-3.5 ${className ?? ""}`}>
      {FACTS.map((fact) => (
        <div key={fact} className="grid content-start gap-0.5">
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
 * Help on every screen (C8-43): what to do now, then a person (ADR-0116): someone of the hiring
 * team who is told at once and answers here, or their address. The app opens no mail program or
 * browser (nothing but the interview may be open), so the address is there to copy.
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
  const live = useLiveHelp();
  const [shown, setShown] = useState(false);
  const open = live?.open ?? shown;
  const setOpen = live?.setOpen ?? setShown;
  const request = live && live.stage !== "ask" ? (live.answer?.help ?? null) : null;
  // Asking takes the whole window: its button is never below the fold.
  const [asking, setAsking] = useState(false);
  const [reporting, setReporting] = useState(false);
  const topics = live?.topics ?? [];
  const person = live && !reporting && (request || asking);
  const plain = !person && !reporting;
  return (
    <>
      <Button variant="quiet" className="relative gap-1.5 px-2.5" onClick={() => setOpen(true)}>
        <Icon name="Help" />
        <span className={compact ? "max-lg:sr-only" : undefined}>{t("open")}</span>
        {live?.unread ? (
          <>
            <span aria-hidden className="absolute top-1.5 left-6 size-2 rounded-full bg-danger" />
            <span className="sr-only">{t("person.unread")}</span>
          </>
        ) : null}
      </Button>
      <Dialog
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (!next) {
            setAsking(false);
            setReporting(false);
          }
        }}
      >
        <DialogContent
          title={reporting ? t("problem.title") : person ? t("person.title") : t("title")}
          closeLabel={t("close")}
          footer={plain ? <Button onClick={() => setOpen(false)}>{t("close")}</Button> : undefined}
        >
          <div className="grid gap-4 text-[0.95rem]">
            {reporting ? (
              live && topics.length > 0 ? (
                <ProblemForm
                  topics={topics}
                  company={live.company}
                  onDone={() => setReporting(false)}
                />
              ) : (
                <ProblemText onDone={() => setReporting(false)} />
              )
            ) : live && request ? (
              <Conversation help={live} request={request} support={support} />
            ) : live && asking ? (
              <AskForm
                help={live}
                interview={interview}
                onSent={() => setAsking(false)}
                onCancel={() => setAsking(false)}
              />
            ) : (
              <>
                {(interview
                  ? (["repeat", "think", "drop"] as const)
                  : (["stuck", "adjust"] as const)
                ).map((topic) => (
                  <Topic key={topic} title={t(`${topic}.title`)}>
                    {t(`${topic}.body`)}
                  </Topic>
                ))}
                <Person live={live} support={support} onAsk={() => setAsking(true)} />
                <Topic title={t("problem.title")}>{t("problem.about")}</Topic>
                <TextButton className="w-fit" onClick={() => setReporting(true)}>
                  {t("problem.start")}
                </TextButton>
              </>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

/** Asking somebody, while there is an interview to ask about; else only the address. */
function Person({
  live,
  support,
  onAsk,
}: {
  live: LiveHelp | null;
  support: SupportContact | null;
  onAsk: () => void;
}) {
  const t = useTranslations("help");
  if (!live || live.topics.length === 0) {
    return (
      <Topic title={t("contactTitle")}>
        <SupportLine support={support} />
      </Topic>
    );
  }
  return (
    <section className="grid gap-2.5">
      <Topic title={t("contactTitle")}>{t("person.body", { company: live.company })}</Topic>
      <Button variant="secondary" className="w-fit" onClick={onAsk}>
        {t("person.start")}
      </Button>
      <p className="text-muted-foreground">
        <SupportLine support={support} />
      </p>
    </section>
  );
}

/** The team answered while the Help window was closed: said under the bar of every screen (the
 * interview has its own line for it). */
export function HelpAnswered() {
  const t = useTranslations("help.person");
  const live = useLiveHelp();
  if (!live?.unread) return null;
  return (
    <Notice
      role="alert"
      tone="accent"
      className="items-center rounded-none border-x-0 border-t-0 px-5 py-2"
      action={
        <Button size="sm" onClick={() => live.setOpen(true)}>
          {t("read")}
        </Button>
      }
    >
      {t("answeredBy", { name: live.unread.author ?? live.company, company: live.company })}
    </Notice>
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
