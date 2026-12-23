"use client";

import {
  Badge,
  type BadgeTone,
  Button,
  Label,
  NativeSelect,
  Skeleton,
  Textarea,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import {
  type ApplicationRounds,
  addRoundNote,
  getApplicationRounds,
  keys,
  RECOMMENDATIONS,
  type Recommendation,
} from "./api";

const TONES: Record<Recommendation, BadgeTone> = {
  strong_hire: "success",
  hire: "success",
  hold: "neutral",
  no_hire: "danger",
  strong_no_hire: "danger",
};

/** What a person can score in a round, 1 to 5 each, all optional. */
const RATINGS = ["technical", "communication", "role_fit"] as const;
type Rating = (typeof RATINGS)[number];

/**
 * Where one candidate stands in the job's rounds: the round they are in, what people noted in
 * each, and every move with who and why. Nothing is shown for a job without rounds. Whoever runs
 * the round writes what they saw here; it informs the decision and moves nobody.
 */
export function CandidateRounds({ applicationId }: { applicationId: string }) {
  const t = useTranslations("jobs.rounds.candidate");
  const titleId = useId();
  const rounds = useQuery({
    queryKey: keys.application(applicationId),
    queryFn: () => getApplicationRounds(applicationId),
  });
  if (rounds.isPending) return <Skeleton className="h-16 w-full" />;
  if (rounds.isError) return <QueryFailed onRetry={() => void rounds.refetch()} />;
  const data = rounds.data;
  if (data.rounds.length === 0 && data.moves.length === 0) return null;
  return (
    <section aria-labelledby={titleId} className="grid gap-2.5 text-sm">
      <h3 id={titleId} className="font-semibold text-[0.9375rem]">
        {t("title")}
      </h3>
      <p>{data.current ? t("current", { name: data.current.name }) : t("none")}</p>
      {data.can_note && data.current ? (
        <div className="surface-card grid gap-3 p-4">
          {data.current.instructions ? (
            <p className="whitespace-pre-line break-words text-muted-foreground">
              {data.current.instructions}
            </p>
          ) : null}
          <NoteForm
            // A move to another round starts an empty note.
            key={data.current.id}
            applicationId={applicationId}
            round={data.current.name}
          />
        </div>
      ) : null}
      <RoundNotes notes={data.notes} />
      <Moves moves={data.moves} />
    </section>
  );
}

function RoundNotes({ notes }: { notes: ApplicationRounds["notes"] }) {
  const t = useTranslations("jobs.rounds.candidate");
  const format = useFormatter();
  if (notes.length === 0) return null;
  return (
    <ul aria-label={t("notes")} className="surface-card divide-y divide-separator">
      {notes.map((note) => (
        <li key={note.id} className="grid gap-1 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{note.round_name}</span>
            <Badge tone={TONES[note.recommendation]}>
              {t(`recommendations.${note.recommendation}`)}
            </Badge>
          </div>
          <p className="whitespace-pre-line break-words">{note.rationale}</p>
          {RATINGS.some((name) => note.ratings[name]) ? (
            <p className="text-muted-foreground">
              {RATINGS.filter((name) => note.ratings[name])
                .map((name) =>
                  t("rated", {
                    name: t(`ratingNames.${name}`),
                    value: note.ratings[name] ?? 0,
                  }),
                )
                .join(" · ")}
            </p>
          ) : null}
          <p className="text-muted-foreground text-xs">
            {t("by", {
              name: note.author_name || t("someone"),
              when: format.dateTime(new Date(note.created_at), {
                dateStyle: "medium",
                timeStyle: "short",
              }),
            })}
          </p>
        </li>
      ))}
    </ul>
  );
}

function Moves({ moves }: { moves: ApplicationRounds["moves"] }) {
  const t = useTranslations("jobs.rounds.candidate");
  const format = useFormatter();
  if (moves.length === 0) return null;
  return (
    <ol aria-label={t("moves")} className="grid gap-2">
      {moves.map((move) => (
        <li key={move.id} className="grid gap-0.5 border-separator border-l-2 pl-3">
          <span>
            {move.from_round
              ? t("moved", { from: move.from_round, to: move.to_round ?? "" })
              : t("entered", { to: move.to_round ?? "" })}
          </span>
          <span className="break-words text-muted-foreground">{move.reason}</span>
          <span className="text-muted-foreground text-xs">
            {t("by", {
              name: move.actor_name || t("someone"),
              when: format.dateTime(new Date(move.created_at), {
                dateStyle: "medium",
                timeStyle: "short",
              }),
            })}
          </span>
        </li>
      ))}
    </ol>
  );
}

function NoteForm({ applicationId, round }: { applicationId: string; round: string }) {
  const t = useTranslations("jobs.rounds.candidate");
  const id = useId();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [recommendation, setRecommendation] = useState<Recommendation | "">("");
  const [rationale, setRationale] = useState("");
  const [ratings, setRatings] = useState<Partial<Record<Rating, string>>>({});
  const save = useMutation({
    mutationFn: (choice: Recommendation) =>
      addRoundNote(applicationId, {
        recommendation: choice,
        ratings: Object.fromEntries(
          Object.entries(ratings).flatMap(([name, value]) =>
            value ? [[name, Number(value)]] : [],
          ),
        ),
        rationale: rationale.trim(),
      }),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.application(applicationId), saved);
      setRecommendation("");
      setRationale("");
      setRatings({});
    },
    onError: (error) => problems.show(error),
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (recommendation && rationale.trim() && !save.isPending) save.mutate(recommendation);
  }
  return (
    <form method="post" noValidate onSubmit={submit} className="grid gap-3">
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-choice`}>{t("recommendation", { round })}</Label>
        <NativeSelect
          id={`${id}-choice`}
          className="w-56"
          value={recommendation}
          onChange={(event) => setRecommendation(event.target.value as Recommendation | "")}
          options={[
            { value: "", label: t("choose") },
            ...RECOMMENDATIONS.map((value) => ({
              value,
              label: t(`recommendations.${value}`),
            })),
          ]}
        />
      </div>
      <fieldset className="grid gap-1.5">
        <legend className="mb-1.5 font-medium text-sm">{t("ratings")}</legend>
        <div className="grid gap-3 sm:grid-cols-3">
          {RATINGS.map((name) => (
            <div key={name} className="grid gap-1">
              <Label
                htmlFor={`${id}-${name}`}
                className="font-normal text-muted-foreground text-xs"
              >
                {t(`ratingNames.${name}`)}
              </Label>
              <NativeSelect
                id={`${id}-${name}`}
                value={ratings[name] ?? ""}
                onChange={(event) => setRatings({ ...ratings, [name]: event.target.value })}
                options={[
                  { value: "", label: t("notRated") },
                  ...[1, 2, 3, 4, 5].map((n) => ({
                    value: String(n),
                    label: t("outOf", { value: n }),
                  })),
                ]}
              />
            </div>
          ))}
        </div>
      </fieldset>
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-why`}>{t("rationale")}</Label>
        <Textarea
          id={`${id}-why`}
          rows={3}
          maxLength={4000}
          value={rationale}
          onChange={(event) => setRationale(event.target.value)}
        />
      </div>
      <Button
        type="submit"
        size="sm"
        variant="secondary"
        className="w-fit"
        disabled={!recommendation || !rationale.trim() || save.isPending}
      >
        {t("save")}
      </Button>
    </form>
  );
}
