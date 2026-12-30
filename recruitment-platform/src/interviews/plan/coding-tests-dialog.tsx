"use client";

import { isApiProblem } from "@hirevion/api-client";
import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  Input,
  Label,
  NativeSelect,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import {
  type CodingApproach,
  type CodingTest,
  type CodingTests,
  codingTestsKey,
  saveCodingTests,
  TEST_KINDS,
} from "./plan-api";

/** The API's limits: more can't be saved. */
const APPROACHES_MAX = 4;
const TESTS_MAX = 30;
type Keyed<T> = T & { id: number };

const NEW_APPROACH: CodingApproach = { name: "", how: "", time: "", space: "", solution: "" };
const NEW_TEST: CodingTest = { name: "", kind: "hidden", args: "[]", expected: "" };
const keyed = <T,>(items: readonly T[]): Keyed<T>[] => items.map((one, id) => ({ ...one, id }));
const plain = <T,>({ id: _, ...item }: Keyed<T>) => item;
const nextId = (items: readonly { id: number }[]) =>
  Math.max(-1, ...items.map((one) => one.id)) + 1;

/**
 * Changes a coding question's accepted approaches and tests. Values are written as JSON, the way
 * the tests hold them; a result left empty is worked out by the approaches. Saving has the whole
 * set run in the sandbox, and it's used again when every approach passes every test.
 */
export function CodingTestsDialog({
  interviewId,
  kitId,
  tests: given,
  onClose,
}: {
  interviewId: string;
  kitId: string;
  tests: CodingTests;
  onClose: () => void;
}) {
  const t = useTranslations("interviews.plan.tests");
  const id = useId();
  const queryClient = useQueryClient();
  // The version these were read at: a change by somebody else in the meantime is refused.
  const [version] = useState(given.version);
  const [anyOrder, setAnyOrder] = useState(given.any_order);
  const [approaches, setApproaches] = useState(() =>
    keyed(given.approaches.length ? given.approaches : [NEW_APPROACH]),
  );
  const [tests, setTests] = useState(() =>
    keyed(given.tests.length ? given.tests : [{ ...NEW_TEST, kind: "visible" as const }]),
  );
  const save = useMutation({
    mutationFn: () =>
      saveCodingTests(kitId, {
        version,
        any_order: anyOrder,
        approaches: approaches.map(plain),
        tests: tests.map(plain),
      }),
    onSuccess: (next) => {
      queryClient.setQueryData(codingTestsKey(interviewId), next);
      toast.success(t("saved"), {});
      onClose();
    },
  });
  const changeApproach = (at: number, change: Partial<CodingApproach>) =>
    setApproaches((all) => all.map((one) => (one.id === at ? { ...one, ...change } : one)));
  const changeTest = (at: number, change: Partial<CodingTest>) =>
    setTests((all) => all.map((one) => (one.id === at ? { ...one, ...change } : one)));
  const missing =
    approaches.some(
      (one) => ![one.name, one.how, one.time, one.space, one.solution].every(filled),
    ) || tests.some((one) => !filled(one.name) || !filled(one.args));
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("changeTitle")}
        description={t("changeHint")}
        closeLabel={t("cancel")}
        className="w-[min(48rem,calc(100vw-2rem))]"
        footer={
          <>
            <Button variant="secondary" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button disabled={missing || save.isPending} onClick={() => save.mutate()}>
              {t("save")}
            </Button>
          </>
        }
      >
        <div className="grid gap-6">
          <fieldset className="grid gap-5">
            <legend className="mb-3 font-medium text-sm">{t("approaches")}</legend>
            {approaches.map((one) => (
              <div key={one.id} className="grid gap-3 rounded-md border border-separator p-4">
                <Field
                  label={t("name")}
                  value={one.name}
                  onChange={(name) => changeApproach(one.id, { name })}
                />
                <Field
                  label={t("how")}
                  value={one.how}
                  rows={2}
                  onChange={(how) => changeApproach(one.id, { how })}
                />
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field
                    label={t("time")}
                    value={one.time}
                    onChange={(time) => changeApproach(one.id, { time })}
                  />
                  <Field
                    label={t("space")}
                    value={one.space}
                    onChange={(space) => changeApproach(one.id, { space })}
                  />
                </div>
                <Field
                  label={given.query ? t("solutionSql") : t("solutionPython")}
                  value={one.solution}
                  rows={8}
                  code
                  onChange={(solution) => changeApproach(one.id, { solution })}
                />
                {approaches.length > 1 ? (
                  <RemoveButton
                    onClick={() => setApproaches((all) => all.filter((it) => it.id !== one.id))}
                  />
                ) : null}
              </div>
            ))}
            {approaches.length < APPROACHES_MAX ? (
              <Button
                size="sm"
                variant="secondary"
                className="w-fit"
                onClick={() =>
                  setApproaches((all) => [...all, { ...NEW_APPROACH, id: nextId(all) }])
                }
              >
                {t("addApproach")}
              </Button>
            ) : null}
          </fieldset>
          <fieldset className="grid gap-5">
            <legend className="mb-3 font-medium text-sm">
              {t("tests", { count: tests.length })}
            </legend>
            <div className="flex items-center gap-2.5">
              <Checkbox
                id={`${id}-order`}
                checked={anyOrder}
                onCheckedChange={(checked) => setAnyOrder(checked === true)}
              />
              <Label htmlFor={`${id}-order`}>{t("anyOrder")}</Label>
            </div>
            {tests.map((one) => (
              <div key={one.id} className="grid gap-3 rounded-md border border-separator p-4">
                <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_14rem]">
                  <Field
                    label={t("name")}
                    value={one.name}
                    onChange={(name) => changeTest(one.id, { name })}
                  />
                  <div className="grid content-start gap-1.5">
                    <Label htmlFor={`${id}-kind-${one.id}`}>{t("kind")}</Label>
                    <NativeSelect
                      id={`${id}-kind-${one.id}`}
                      value={one.kind}
                      onChange={(event) =>
                        changeTest(one.id, { kind: event.target.value as CodingTest["kind"] })
                      }
                      options={TEST_KINDS.map((kind) => ({
                        value: kind,
                        label: t(`kinds.${kind}`),
                      }))}
                    />
                  </div>
                </div>
                <Field
                  label={t("args")}
                  value={one.args}
                  rows={2}
                  code
                  onChange={(args) => changeTest(one.id, { args })}
                />
                <Field
                  label={t("expected")}
                  value={one.expected ?? ""}
                  rows={2}
                  code
                  onChange={(expected) => changeTest(one.id, { expected })}
                />
                {tests.length > 1 ? (
                  <RemoveButton
                    onClick={() => setTests((all) => all.filter((it) => it.id !== one.id))}
                  />
                ) : null}
              </div>
            ))}
            {tests.length < TESTS_MAX ? (
              <Button
                size="sm"
                variant="secondary"
                className="w-fit"
                onClick={() => setTests((all) => [...all, { ...NEW_TEST, id: nextId(all) }])}
              >
                {t("addTest")}
              </Button>
            ) : null}
          </fieldset>
          {save.isError ? (
            <p role="alert" className="text-danger text-sm">
              {isApiProblem(save.error) && save.error.status < 500
                ? save.error.detail || t("failed")
                : t("failed")}
            </p>
          ) : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}

const filled = (text: string) => text.trim() !== "";

function RemoveButton({ onClick }: { onClick: () => void }) {
  const t = useTranslations("interviews.plan.tests");
  return (
    <Button size="sm" variant="ghost" className="w-fit" onClick={onClick}>
      {t("remove")}
    </Button>
  );
}

function Field({
  label,
  value,
  onChange,
  rows,
  code = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  /** A larger box of this many lines. */
  rows?: number;
  code?: boolean;
}) {
  const id = useId();
  return (
    <div className="grid content-start gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {rows ? (
        <Textarea
          id={id}
          rows={rows}
          spellCheck={!code}
          className={code ? "font-mono text-xs" : undefined}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      ) : (
        <Input id={id} value={value} onChange={(event) => onChange(event.target.value)} />
      )}
    </div>
  );
}
