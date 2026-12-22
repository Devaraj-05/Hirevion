"use client";

import { Button, Input, Label, NativeSelect } from "@hirevion/ui";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import type { RuleBody } from "./api";

export const MATCHES = ["name", "path", "publisher", "signature", "hash", "window_title"] as const;
type Match = (typeof MATCHES)[number];

/** A new block or allow rule: what to match, and for a block its category. A block by name
 * needs a second condition (PRD §61: never by name alone), so the form asks for one. */
export function RuleForm({
  categories,
  pending,
  onSubmit,
}: {
  categories: { key: string; name: string }[];
  pending: boolean;
  /** Resolves once saved: the fields clear then, and stay for a refused rule. */
  onSubmit: (body: RuleBody) => Promise<unknown>;
}) {
  const t = useTranslations("admin.proctoring.rules");
  const id = useId();
  const [action, setAction] = useState<"block" | "allow">("block");
  const [match, setMatch] = useState<Match>("publisher");
  const [value, setValue] = useState("");
  const [category, setCategory] = useState(categories[0]?.key ?? "");
  const [extraMatch, setExtraMatch] = useState<Match>("publisher");
  const [extraValue, setExtraValue] = useState("");
  const [label, setLabel] = useState("");
  const needsMore = action === "block" && match === "name";
  const matchOptions = MATCHES.map((m) => ({ value: m, label: t(`matches.${m}`) }));
  return (
    <form
      method="post"
      className="grid gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        // The categories can arrive after the form first renders: the select then shows the
        // first one while the state is still empty (review).
        const chosen = category || categories[0]?.key || null;
        onSubmit({
          action,
          match,
          value: value.trim(),
          label: label.trim(),
          category: action === "block" ? chosen : null,
          conditions:
            needsMore && extraValue.trim() ? [{ match: extraMatch, value: extraValue.trim() }] : [],
        }).then(
          () => {
            setValue("");
            setExtraValue("");
            setLabel("");
          },
          () => undefined,
        );
      }}
    >
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="grid gap-1">
          <Label htmlFor={`${id}-action`}>{t("action")}</Label>
          <NativeSelect
            id={`${id}-action`}
            value={action}
            onChange={(event) => setAction(event.target.value as "block" | "allow")}
            options={[
              { value: "block", label: t("block") },
              { value: "allow", label: t("allow") },
            ]}
          />
        </div>
        <div className="grid gap-1">
          <Label htmlFor={`${id}-match`}>{t("match")}</Label>
          <NativeSelect
            id={`${id}-match`}
            value={match}
            onChange={(event) => setMatch(event.target.value as Match)}
            options={matchOptions}
          />
        </div>
        <div className="grid gap-1">
          <Label htmlFor={`${id}-value`}>{t("value")}</Label>
          <Input
            id={`${id}-value`}
            required
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
        </div>
      </div>
      {needsMore ? (
        <div className="grid gap-3 sm:grid-cols-[12rem_1fr]">
          <div className="grid gap-1">
            <Label htmlFor={`${id}-extra-match`}>{t("andMatch")}</Label>
            <NativeSelect
              id={`${id}-extra-match`}
              value={extraMatch}
              onChange={(event) => setExtraMatch(event.target.value as Match)}
              options={matchOptions.filter((option) => option.value !== "name")}
            />
          </div>
          <div className="grid gap-1">
            <Label htmlFor={`${id}-extra-value`}>{t("andValue")}</Label>
            <Input
              id={`${id}-extra-value`}
              required
              value={extraValue}
              onChange={(event) => setExtraValue(event.target.value)}
            />
          </div>
          <p className="text-muted-foreground text-xs sm:col-span-2">{t("nameAlone")}</p>
        </div>
      ) : null}
      <div className="grid gap-3 sm:grid-cols-2">
        {action === "block" ? (
          <div className="grid gap-1">
            <Label htmlFor={`${id}-category`}>{t("category")}</Label>
            <NativeSelect
              id={`${id}-category`}
              value={category || categories[0]?.key || ""}
              onChange={(event) => setCategory(event.target.value)}
              options={categories.map((c) => ({ value: c.key, label: c.name }))}
            />
          </div>
        ) : null}
        <div className="grid gap-1">
          <Label htmlFor={`${id}-label`}>{t("label")}</Label>
          <Input
            id={`${id}-label`}
            value={label}
            maxLength={120}
            onChange={(event) => setLabel(event.target.value)}
          />
        </div>
      </div>
      <div>
        <Button type="submit" disabled={pending || !value.trim()}>
          {t("add")}
        </Button>
      </div>
    </form>
  );
}
