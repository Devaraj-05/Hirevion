import { useEffect, useRef, useSyncExternalStore } from "react";
import { Button, Notice, Panel, Spinner } from "../../ui/kit";
import { browser } from "../runtime";
import { systemName } from "../support";
import { say } from "../texts";

/** Asks for the whole screen, over whatever the page shows: a browser opens its picker only for a
 * press. During the interview it can't be put off, but nothing behind it stops. */
export function SharePanel() {
  const { share } = browser();
  const asking = useSyncExternalStore(share.asking.subscribe, share.asking.get);
  const dialog = useRef<HTMLDialogElement>(null);
  const open = asking !== null;
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open]);
  const mac = systemName(navigator.userAgent) === "macOS";
  return (
    <dialog
      ref={dialog}
      aria-labelledby="share-title"
      // Esc would take the question away without an answer.
      onCancel={(event) => event.preventDefault()}
      className="m-auto w-full max-w-[34rem] bg-transparent p-4 text-foreground backdrop:bg-black/40"
    >
      {asking ? (
        <Panel className="grid gap-4 p-6">
          <h2 id="share-title" className="font-semibold text-[1.2rem]">
            {say(asking.again ? "share.again" : "share.title")}
          </h2>
          <p className="text-[0.95rem]">{say(asking.again ? "share.leadAgain" : "share.lead")}</p>
          {asking.problem ? <Notice role="alert">{say(`share.${asking.problem}`)}</Notice> : null}
          {mac && asking.problem ? (
            <p className="text-[0.93rem] text-muted-foreground">{say("share.mac")}</p>
          ) : null}
          {asking.busy ? (
            <p role="status" className="flex items-center gap-3 text-[0.95rem]">
              <Spinner />
              {say("share.busy")}
            </p>
          ) : (
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => void share.choose()}>{say("share.button")}</Button>
              {asking.needed ? null : (
                <Button variant="quiet" onClick={() => share.notNow()}>
                  {say("share.notNow")}
                </Button>
              )}
            </div>
          )}
        </Panel>
      ) : null}
    </dialog>
  );
}
