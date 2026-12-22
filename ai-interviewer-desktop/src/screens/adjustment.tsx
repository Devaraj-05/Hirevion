import { Checkbox, Label, Textarea } from "@hirevion/ui";
import { useId, useState } from "react";
import { useTranslations } from "use-intl";
import { ACCOMMODATION_KINDS, type AccommodationKind, commands } from "../native/commands";
import { Button, Notice } from "../ui/kit";
import { type ErrorKey, errorKey } from "./errors";

/**
 * Asking for an adjustment (PRD §83): from the interview's row before the candidate prepares
 * (C8-43), and from the terms for someone who can't agree to them. A recruiter decides.
 */
export function AdjustmentForm({
  interviewId,
  onError,
}: {
  interviewId: string;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("adjustment");
  const errors = useTranslations("errors");
  const id = useId();
  const [kinds, setKinds] = useState<AccommodationKind[]>([]);
  const [note, setNote] = useState("");
  const [state, setState] = useState<"editing" | "sending" | "sent">("editing");
  const [error, setError] = useState<ErrorKey | null>(null);

  async function send() {
    setState("sending");
    setError(null);
    try {
      await commands.requestAccommodations(interviewId, kinds, note.trim());
      setState("sent");
    } catch (failure) {
      onError(failure);
      setError(errorKey(failure));
      setState("editing");
    }
  }

  if (state === "sent") return <Notice tone="success">{t("sent")}</Notice>;
  return (
    <div className="grid gap-4">
      <fieldset className="grid gap-2.5">
        <legend className="mb-2.5 font-medium">{t("what")}</legend>
        {ACCOMMODATION_KINDS.map((kind) => (
          <div key={kind} className="flex items-start gap-2.5">
            <Checkbox
              id={`${id}-${kind}`}
              className="mt-0.5"
              checked={kinds.includes(kind)}
              onCheckedChange={(checked) =>
                setKinds((now) =>
                  checked === true ? [...now, kind] : now.filter((one) => one !== kind),
                )
              }
            />
            <Label htmlFor={`${id}-${kind}`} className="font-normal text-[0.95rem]">
              {t(`kinds.${kind}`)}
            </Label>
          </div>
        ))}
      </fieldset>
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-note`}>{t("note")}</Label>
        <Textarea
          id={`${id}-note`}
          rows={3}
          className="rounded-[4px] text-[0.95rem]"
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </div>
      {error ? (
        <Notice role="alert" tone="danger">
          {errors(error)}
        </Notice>
      ) : null}
      <Button
        variant="secondary"
        className="w-fit"
        disabled={state === "sending" || (kinds.length === 0 && !note.trim())}
        onClick={() => void send()}
      >
        {t(state === "sending" ? "sending" : "send")}
      </Button>
    </div>
  );
}
