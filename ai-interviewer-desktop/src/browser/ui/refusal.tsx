import type { ReactNode } from "react";
import { Mark } from "../../ui/brand";
import { Button, Panel, ScreenTitle, Spinner } from "../../ui/kit";
import type { Support } from "../support";
import { say } from "../texts";

/** The page instead of the interview: why it can't be held here, and what to do. */
export function Instead({
  title,
  lead,
  children,
}: {
  title: string;
  lead: string;
  children?: ReactNode;
}) {
  return (
    <main className="grid h-full place-items-center overflow-y-auto p-6">
      <Panel className="grid w-full max-w-[36rem] gap-5 p-8">
        <Mark />
        <ScreenTitle id="instead" title={title} lead={lead} />
        {children}
      </Panel>
    </main>
  );
}

export function Refused({ support }: { support: Support }) {
  const why = support.refusal ?? "missing";
  const list = support.missing.map((name) => say(`support.feature.${name}`)).join(", ");
  return (
    <Instead title={say(`support.${why}.title`)} lead={say(`support.${why}.body`)}>
      {list ? (
        <p className="text-[0.93rem] text-muted-foreground">{say("support.lacks", { list })}</p>
      ) : null}
    </Instead>
  );
}

/** Another tab holds the interview; this one goes on when that one is closed. */
export function OtherTab() {
  return <Instead title={say("other.title")} lead={say("other.body")} />;
}

/** The page couldn't store anything. */
export function Broken() {
  return (
    <Instead title={say("broken.title")} lead={say("broken.body")}>
      <Button className="w-fit" onClick={() => window.location.reload()}>
        {say("broken.retry")}
      </Button>
    </Instead>
  );
}

export function Waiting() {
  return (
    <p role="status" className="grid h-full place-items-center">
      <span className="flex items-center gap-3">
        <Spinner />
        {say("loading")}
      </span>
    </p>
  );
}
