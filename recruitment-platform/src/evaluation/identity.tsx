"use client";

import type { components } from "@hirevion/api-client";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Label,
  RadioGroup,
  RadioItem,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { apiClient } from "@/data/api";

type Comparison = components["schemas"]["IdentityComparison"];
type Photo = Comparison["photos"][number];
type Decision = components["schemas"]["IdentityDecisionBody"];
type Outcome = Decision["outcome"];

const OUTCOMES = ["same_person", "not_sure", "different_person"] as const satisfies Outcome[];
const TONES = { same_person: "success", not_sure: "warning", different_person: "danger" } as const;

const keyOf = (interviewId: string) => ["interviews", interviewId, "identity-check"] as const;

async function getComparison(interviewId: string): Promise<Comparison | null> {
  const { data } = await apiClient().GET("/api/v1/interviews/{interview_id}/identity-check", {
    params: { path: { interview_id: interviewId } },
  });
  return data ?? null;
}

async function getPhoto(interviewId: string, photoId: string): Promise<Blob> {
  const { data } = await apiClient().GET(
    "/api/v1/interviews/{interview_id}/identity-check/photos/{photo_id}",
    { params: { path: { interview_id: interviewId, photo_id: photoId } }, parseAs: "blob" },
  );
  if (!data) throw new Error("The API answered without a picture");
  return data as unknown as Blob;
}

async function recordDecision(interviewId: string, body: Decision): Promise<Comparison> {
  const { data } = await apiClient().POST(
    "/api/v1/interviews/{interview_id}/identity-check/decision",
    { params: { path: { interview_id: interviewId } }, body },
  );
  if (!data) throw new Error("The API answered without a body");
  return data;
}

/**
 * Who took the interview (Q124, ADR-0162): the candidate's photo and ID beside three stills of
 * the interview, for a person to compare. No software compared them, and the page says so. The
 * answer is a note for the team; nothing follows from it by itself. The photos open only when
 * asked for, because each look is logged, and so that nobody's face stands beside their score.
 */
export function IdentityCheck({
  interviewId,
  canDecide,
}: {
  interviewId: string;
  canDecide: boolean;
}) {
  const t = useTranslations("evaluation.identity");
  const format = useFormatter();
  const [open, setOpen] = useState(false);
  const [again, setAgain] = useState(false);
  const found = useQuery({
    queryKey: keyOf(interviewId),
    queryFn: () => getComparison(interviewId),
    retry: false,
  });
  const check = found.data;
  if (!check || check.state === "off") return null;
  const day = (value: string) => format.dateTime(new Date(value), { dateStyle: "medium" });
  const { decision, photos } = check;
  const deciding = canDecide && check.state !== "before" && (decision === null || again);
  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center gap-3">
        <CardTitle>{t("title")}</CardTitle>
        {decision ? (
          <Badge tone={TONES[decision.outcome]}>{t(`outcomes.${decision.outcome}`)}</Badge>
        ) : null}
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        <p className="max-w-prose text-muted-foreground">
          {t(`states.${check.state}`)} {t("byPeople")}
        </p>
        {check.refused.length > 0 ? (
          <p className="max-w-prose">
            {t(check.refused.includes("identity_photo") ? "refusedPhoto" : "refusedDocument")}
          </p>
        ) : check.other_way_at ? (
          <p className="max-w-prose">{t("chose", { date: day(check.other_way_at) })}</p>
        ) : null}

        {photos.length > 0 ? (
          open ? (
            <Photos interviewId={interviewId} photos={photos} />
          ) : (
            <Button variant="secondary" className="w-fit" onClick={() => setOpen(true)}>
              {t("open", { count: photos.length })}
            </Button>
          )
        ) : null}

        {decision ? (
          <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[10rem_minmax(0,1fr)]">
            <dt className="text-muted-foreground">{t("recorded")}</dt>
            <dd>
              {t("recordedBy", {
                name: decision.decided_by_name,
                date: day(decision.decided_at),
                method: t(`methods.${decision.method}`),
              })}
            </dd>
            {decision.note ? (
              <>
                <dt className="text-muted-foreground">{t("note")}</dt>
                <dd className="max-w-prose whitespace-pre-line">{decision.note}</dd>
              </>
            ) : null}
          </dl>
        ) : null}

        {deciding ? (
          <DecisionForm
            interviewId={interviewId}
            hasPhoto={photos.some((photo) => photo.kind === "face")}
            onSaved={() => setAgain(false)}
          />
        ) : null}
        {canDecide && decision && !again ? (
          <Button variant="secondary" size="sm" className="w-fit" onClick={() => setAgain(true)}>
            {t("change")}
          </Button>
        ) : null}

        <p className="text-muted-foreground text-xs">
          {check.photos_deleted_at
            ? t("deletedOn", { date: day(check.photos_deleted_at) })
            : check.delete_by
              ? t("deleteBy", { date: day(check.delete_by) })
              : null}
        </p>
      </CardContent>
    </Card>
  );
}

/** What the candidate gave on the left, what the interview's camera saw on the right. */
function Photos({ interviewId, photos }: { interviewId: string; photos: Photo[] }) {
  const t = useTranslations("evaluation.identity");
  const groups = [
    { key: "given", of: photos.filter((p) => p.kind === "face" || p.kind === "document") },
    { key: "seen", of: photos.filter((p) => p.kind !== "face" && p.kind !== "document") },
  ] as const;
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      {groups.map(({ key, of }) => (
        <section key={key} aria-label={t(`groups.${key}`)} className="grid content-start gap-3">
          <h4 className="font-medium">{t(`groups.${key}`)}</h4>
          {of.length === 0 ? <p className="text-muted-foreground">{t(`none.${key}`)}</p> : null}
          {of.map((photo) => (
            <Picture key={photo.id} interviewId={interviewId} photo={photo} />
          ))}
        </section>
      ))}
    </div>
  );
}

function Picture({ interviewId, photo }: { interviewId: string; photo: Photo }) {
  const t = useTranslations("evaluation.identity");
  const picture = useQuery({
    queryKey: [...keyOf(interviewId), "photo", photo.id],
    queryFn: () => getPhoto(interviewId, photo.id),
    retry: false,
    // Not kept in memory once the card is closed.
    gcTime: 0,
    staleTime: Number.POSITIVE_INFINITY,
    refetchOnWindowFocus: false,
  });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!picture.data) return;
    const made = URL.createObjectURL(picture.data);
    setUrl(made);
    return () => URL.revokeObjectURL(made);
  }, [picture.data]);
  const name =
    photo.kind === "document" && photo.document_type
      ? t("document", { document: t(`documents.${photo.document_type}`) })
      : t(`kinds.${photo.kind}`);
  return (
    <figure className="grid gap-1.5">
      <div
        className="overflow-hidden rounded-md border border-separator bg-surface-sunken"
        style={{ aspectRatio: `${photo.width} / ${photo.height}` }}
      >
        {url ? (
          // biome-ignore lint/performance/noImgElement: a decrypted picture in memory, never a URL to optimise.
          <img src={url} alt={name} className="size-full object-contain" />
        ) : (
          <p role="status" className="p-4 text-muted-foreground">
            {picture.isError ? t("failed") : t("opening")}
          </p>
        )}
      </div>
      <figcaption className="text-muted-foreground text-xs">
        {name}
        {photo.covered ? ` · ${t("covered")}` : null}
      </figcaption>
    </figure>
  );
}

function DecisionForm({
  interviewId,
  hasPhoto,
  onSaved,
}: {
  interviewId: string;
  hasPhoto: boolean;
  onSaved: () => void;
}) {
  const t = useTranslations("evaluation.identity");
  const problems = useAdminProblem();
  const client = useQueryClient();
  const id = useId();
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [method, setMethod] = useState<"photos" | "another_way">(
    hasPhoto ? "photos" : "another_way",
  );
  const [note, setNote] = useState("");
  const [tried, setTried] = useState(false);
  const noteNeeded = outcome !== "same_person" || method === "another_way";
  const missing = noteNeeded && note.trim() === "";
  const save = useMutation({
    mutationFn: (body: Decision) => recordDecision(interviewId, body),
    onSuccess: (next) => {
      client.setQueryData(keyOf(interviewId), next);
      toast.success(t("saved"), {});
      onSaved();
    },
    onError: problems.show,
  });
  return (
    <form
      method="post"
      noValidate
      className="grid gap-4 border-separator border-t pt-4"
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (outcome && !missing) save.mutate({ outcome, method, note: note.trim() });
      }}
    >
      <fieldset className="grid gap-2">
        <legend className="mb-2 font-medium">{t("question")}</legend>
        <RadioGroup
          aria-label={t("question")}
          value={outcome ?? ""}
          onValueChange={(value) => setOutcome(value as Outcome)}
        >
          {OUTCOMES.map((value) => (
            <div key={value} className="flex items-center gap-2">
              <RadioItem id={`${id}-${value}`} value={value} />
              <Label htmlFor={`${id}-${value}`} className="font-normal">
                {t(`outcomes.${value}`)}
              </Label>
            </div>
          ))}
        </RadioGroup>
        {tried && !outcome ? (
          <p role="alert" className="text-danger text-xs">
            {t("choose")}
          </p>
        ) : null}
      </fieldset>
      {hasPhoto ? (
        <fieldset className="grid gap-2">
          <legend className="mb-2 font-medium">{t("how")}</legend>
          <RadioGroup
            aria-label={t("how")}
            value={method}
            onValueChange={(value) => setMethod(value as typeof method)}
          >
            {(["photos", "another_way"] as const).map((value) => (
              <div key={value} className="flex items-center gap-2">
                <RadioItem id={`${id}-${value}`} value={value} />
                <Label htmlFor={`${id}-${value}`} className="font-normal">
                  {t(`methods.${value}`)}
                </Label>
              </div>
            ))}
          </RadioGroup>
        </fieldset>
      ) : null}
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-note`}>{t(noteNeeded ? "noteLabel" : "noteOptional")}</Label>
        <Textarea
          id={`${id}-note`}
          rows={3}
          maxLength={1000}
          value={note}
          aria-invalid={tried && missing ? true : undefined}
          aria-describedby={`${id}-hint`}
          onChange={(event) => setNote(event.target.value)}
        />
        <p
          id={`${id}-hint`}
          className={tried && missing ? "text-danger text-xs" : "text-muted-foreground text-xs"}
        >
          {tried && missing ? t("noteMissing") : t("noteHint")}
        </p>
      </div>
      {outcome === "different_person" ? (
        <p className="max-w-prose rounded-md border border-warning/40 bg-warning-subtle px-3 py-2">
          {t("nothingFollows")}
        </p>
      ) : null}
      <Button type="submit" className="w-fit" disabled={save.isPending}>
        {t("save")}
      </Button>
    </form>
  );
}
