"use client";

import { Badge, Button, EmptyState, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ListChecks } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { type DefaultRound, getDefaultRounds, keys, saveDefaultRounds } from "@/rounds/api";
import { RoundEditor } from "@/rounds/round-editor";
import { LeaveGuard } from "./leave-guard";
import { SettingsPage } from "./settings-page";

/** Settings > Hiring rounds (ADR-0124): the rounds a new job is offered. Jobs that have rounds
 * keep theirs. */
export function RoundsSettings() {
  const t = useTranslations("settings.rounds");
  const rounds = useQuery({ queryKey: keys.defaults, queryFn: getDefaultRounds });
  return (
    <SettingsPage intro={t("intro")} query={rounds}>
      {(value) => <Rounds value={value} />}
    </SettingsPage>
  );
}

function Rounds({ value }: { value: DefaultRound[] }) {
  const t = useTranslations("settings.rounds");
  const words = useTranslations("jobs.rounds");
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const save = useMutation({
    mutationFn: saveDefaultRounds,
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.defaults, saved);
      setEditing(false);
      toast.success(words("saved"), {});
    },
  });
  const edit = () => {
    save.reset();
    setEditing(true);
  };
  if (editing) {
    return (
      <>
        <LeaveGuard changed={!save.isPending} />
        <RoundEditor
          shared
          rounds={value}
          choices={undefined}
          pending={save.isPending}
          error={save.error}
          onSave={(body) =>
            save.mutate(
              body.map(({ name, kind, instructions }) => ({
                name,
                kind,
                instructions: instructions ?? "",
              })),
            )
          }
          onCancel={() => setEditing(false)}
        />
      </>
    );
  }
  if (value.length === 0) {
    return (
      <EmptyState
        icon={<ListChecks />}
        title={t("emptyTitle")}
        description={t("empty")}
        action={<Button onClick={edit}>{words("setUp")}</Button>}
      />
    );
  }
  return (
    <div className="grid gap-4">
      <ol className="surface-card divide-y divide-separator">
        {value.map((round, index) => (
          <li key={round.name} className="grid gap-1 px-5 py-3.5 text-sm">
            <span className="flex flex-wrap items-center gap-2 font-medium">
              <span className="text-muted-foreground tabular-nums">{index + 1}</span>
              {round.name}
              <Badge tone="neutral">{words(`kinds.${round.kind}`)}</Badge>
            </span>
            {round.instructions ? (
              <span className="whitespace-pre-wrap text-muted-foreground">
                {round.instructions}
              </span>
            ) : null}
          </li>
        ))}
      </ol>
      <Button variant="secondary" className="justify-self-start" onClick={edit}>
        {words("edit")}
      </Button>
    </div>
  );
}
