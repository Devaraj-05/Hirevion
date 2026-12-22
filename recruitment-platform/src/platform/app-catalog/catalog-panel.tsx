"use client";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  NativeSelect,
  Skeleton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import {
  type AppCategory,
  createPlatformRule,
  deletePlatformRule,
  listCategories,
  listPlatformRules,
  proctoringKeys,
  type RuleBody,
  saveCategory,
} from "@/admin/proctoring/api";
import { RuleForm } from "@/admin/proctoring/rule-form";

/** Platform → App catalogue (D5-2 SP-22; PRD §61): the categories a blocking rule belongs to,
 * with what a hit weighs, and the rules every organisation inherits. */
export function CatalogPanel() {
  const t = useTranslations("platform.appCatalog");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const categories = useQuery({ queryKey: proctoringKeys.categories, queryFn: listCategories });
  const rules = useQuery({ queryKey: proctoringKeys.platformRules, queryFn: listPlatformRules });
  const save = useMutation({
    mutationFn: (category: Pick<AppCategory, "key" | "name" | "description" | "severity">) =>
      saveCategory({
        key: category.key,
        name: category.name,
        description: category.description,
        severity: category.severity as "WARNING" | "CRITICAL",
      }),
    onSuccess: () => {
      toast.success(t("saved"), {});
      void queryClient.invalidateQueries({ queryKey: proctoringKeys.categories });
    },
    onError: problems.show,
  });
  const refreshRules = () =>
    void queryClient.invalidateQueries({ queryKey: proctoringKeys.platformRules });
  const create = useMutation({
    mutationFn: (body: RuleBody) => createPlatformRule(body),
    onSuccess: () => {
      toast.success(t("ruleAdded"), {});
      refreshRules();
    },
    onError: problems.show,
  });
  const remove = useMutation({
    mutationFn: (id: string) => deletePlatformRule(id),
    onSuccess: refreshRules,
    onError: problems.show,
  });
  return (
    <div className="grid gap-6">
      <Card className="max-w-4xl">
        <CardHeader>
          <CardTitle>{t("categoriesTitle")}</CardTitle>
          <p className="text-muted-foreground text-sm">{t("categoriesLead")}</p>
        </CardHeader>
        <CardContent className="grid gap-4">
          {!categories.data ? (
            <Skeleton className="h-24 w-full" />
          ) : (
            <ul className="grid gap-2">
              {categories.data.map((category) => (
                <li
                  key={category.key}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border/70 px-3 py-2"
                >
                  <div className="grid gap-0.5 text-sm">
                    <span className="font-medium">{category.name}</span>
                    <span className="font-mono text-muted-foreground text-xs">{category.key}</span>
                  </div>
                  <NativeSelect
                    aria-label={t("severityOf", { name: category.name })}
                    value={category.severity}
                    onChange={(event) => save.mutate({ ...category, severity: event.target.value })}
                    options={[
                      { value: "WARNING", label: t("warning") },
                      { value: "CRITICAL", label: t("critical") },
                    ]}
                    className="h-8 w-36 text-xs"
                  />
                </li>
              ))}
            </ul>
          )}
          <NewCategory onSave={(category) => save.mutateAsync(category)} pending={save.isPending} />
        </CardContent>
      </Card>
      <Card className="max-w-4xl">
        <CardHeader>
          <CardTitle>{t("rulesTitle")}</CardTitle>
          <p className="text-muted-foreground text-sm">{t("rulesLead")}</p>
        </CardHeader>
        <CardContent className="grid gap-4">
          {!rules.data ? (
            <Skeleton className="h-24 w-full" />
          ) : (
            <ul className="grid gap-2">
              {rules.data.map((rule) => (
                <li
                  key={rule.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border/70 px-3 py-2 text-sm"
                >
                  <span className="flex flex-wrap items-center gap-2">
                    <Badge tone={rule.action === "block" ? "danger" : "success"}>
                      {rule.action === "block" ? t("block") : t("allow")}
                    </Badge>
                    {rule.label || rule.value}
                    <span className="text-muted-foreground text-xs">
                      {t("matchValue", { match: rule.match, value: rule.value })}
                    </span>
                  </span>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={t("removeOf", { rule: rule.label || rule.value })}
                    onClick={() => remove.mutate(rule.id)}
                  >
                    {t("remove")}
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <RuleForm
            categories={(categories.data ?? []).map((c) => ({ key: c.key, name: c.name }))}
            pending={create.isPending}
            onSubmit={(body) => create.mutateAsync(body)}
          />
        </CardContent>
      </Card>
    </div>
  );
}

function NewCategory({
  onSave,
  pending,
}: {
  onSave: (category: {
    key: string;
    name: string;
    description: string;
    severity: string;
  }) => Promise<unknown>;
  pending: boolean;
}) {
  const t = useTranslations("platform.appCatalog");
  const id = useId();
  const [key, setKey] = useState("");
  const [name, setName] = useState("");
  const [severity, setSeverity] = useState("WARNING");
  return (
    <form
      method="post"
      className="grid gap-3 border-border/70 border-t pt-4 sm:grid-cols-[1fr_1fr_10rem_auto] sm:items-end"
      onSubmit={(event) => {
        event.preventDefault();
        // Cleared once saved; a refused key stays to be corrected.
        onSave({ key: key.trim(), name: name.trim(), description: "", severity }).then(
          () => {
            setKey("");
            setName("");
          },
          () => undefined,
        );
      }}
    >
      <div className="grid gap-1">
        <Label htmlFor={`${id}-key`}>{t("key")}</Label>
        <Input id={`${id}-key`} required value={key} onChange={(e) => setKey(e.target.value)} />
      </div>
      <div className="grid gap-1">
        <Label htmlFor={`${id}-name`}>{t("name")}</Label>
        <Input id={`${id}-name`} required value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="grid gap-1">
        <Label htmlFor={`${id}-severity`}>{t("severity")}</Label>
        <NativeSelect
          id={`${id}-severity`}
          value={severity}
          onChange={(e) => setSeverity(e.target.value)}
          options={[
            { value: "WARNING", label: t("warning") },
            { value: "CRITICAL", label: t("critical") },
          ]}
        />
      </div>
      <Button type="submit" disabled={pending || !key.trim() || !name.trim()}>
        {t("addCategory")}
      </Button>
    </form>
  );
}
