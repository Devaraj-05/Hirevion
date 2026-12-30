import { useSyncExternalStore } from "react";
import { Notice } from "../../ui/kit";
import { browser } from "../runtime";
import { say } from "../texts";

const TONE = {
  sending: "accent",
  checking: "accent",
  done: "success",
  incomplete: "warning",
  "signed-out": "warning",
} as const;

/** After the interview: whether the page may be closed yet. A page that is closed sends nothing,
 * where the app goes on in the background. */
export function UploadBar() {
  const { recordings } = browser();
  const { phase, left } = useSyncExternalStore(
    recordings.progress.subscribe,
    recordings.progress.get,
  );
  if (phase === "idle") return null;
  return (
    <div className="fixed inset-x-0 bottom-0 z-40 p-4" data-upload={phase}>
      <Notice tone={TONE[phase]} className="mx-auto max-w-[40rem] bg-surface">
        {say(`upload.${phase}`, { left })}
      </Notice>
    </div>
  );
}
