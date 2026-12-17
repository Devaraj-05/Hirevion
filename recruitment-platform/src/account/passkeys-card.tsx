"use client";

import { isApiProblem } from "@hirevion/api-client";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  Form,
  FormField,
  Input,
  Skeleton,
} from "@hirevion/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useEffect, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import {
  listPasskeys,
  type Passkey,
  registerPasskey,
  removePasskey,
  renamePasskey,
} from "@/auth/passkeys";
import { PasskeyError, passkeysSupported } from "@/auth/webauthn";
import { z } from "@/config/zod";

const PASSKEYS = ["auth", "passkeys"] as const;

/**
 * Passkeys in Account (D4-5, ADR-0102): sign in with the device's lock instead of a password.
 * Adding or removing one confirms the password (or a passkey) first.
 */
export function PasskeysCard() {
  const t = useTranslations("account.passkeys");
  const format = useFormatter();
  const withStepUp = useStepUp();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const passkeys = useQuery({ queryKey: PASSKEYS, queryFn: listPasskeys });
  const [supported, setSupported] = useState(true);
  const [naming, setNaming] = useState<"new" | Passkey | null>(null);
  const [removing, setRemoving] = useState<Passkey | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: PASSKEYS });

  useEffect(() => setSupported(passkeysSupported()), []);

  const remove = useMutation({
    mutationFn: (passkey: Passkey) => withStepUp(() => removePasskey(passkey.id)),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
    onError: problems.show,
  });

  function failed(error: unknown) {
    if (error instanceof PasskeyError) {
      setFailure(t(`failure.${error.reason}`));
    } else if (isApiProblem(error) && error.code !== "step-up-required") {
      problems.show(error);
    }
  }

  let body: React.ReactNode;
  if (passkeys.isPending) {
    body = <Skeleton className="h-16 w-full" />;
  } else if (passkeys.isError) {
    body = (
      <p role="alert" className="text-danger text-sm">
        {t("loadFailed")}
      </p>
    );
  } else if (passkeys.data.length === 0) {
    body = <p className="text-muted-foreground text-sm">{t("none")}</p>;
  } else {
    body = (
      <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
        {passkeys.data.map((passkey) => (
          <li key={passkey.id} className="flex flex-wrap items-center gap-3 px-3 py-2">
            <div className="flex min-w-0 flex-1 flex-col">
              <span className="flex items-center gap-2 font-medium text-sm">
                <span className="truncate">{passkey.name}</span>
                {passkey.synced ? <Badge tone="neutral">{t("synced")}</Badge> : null}
              </span>
              <span className="text-muted-foreground text-xs">
                {t("added", {
                  date: format.dateTime(new Date(passkey.created_at), { dateStyle: "medium" }),
                })}
                {" · "}
                {passkey.last_used_at
                  ? t("lastUsed", {
                      date: format.dateTime(new Date(passkey.last_used_at), {
                        dateStyle: "medium",
                      }),
                    })
                  : t("neverUsed")}
              </span>
            </div>
            <div className="flex gap-2">
              <Button
                type="button"
                size="sm"
                variant="ghost"
                aria-label={t("renameLabel", { name: passkey.name })}
                onClick={() => setNaming(passkey)}
              >
                {t("rename")}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                aria-label={t("removeLabel", { name: passkey.name })}
                onClick={() => setRemoving(passkey)}
              >
                {t("remove")}
              </Button>
            </div>
          </li>
        ))}
      </ul>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <p className="text-muted-foreground text-sm">{t("intro")}</p>
        {body}
        {failure ? (
          <p role="alert" className="text-danger text-sm">
            {failure}
          </p>
        ) : null}
        {supported ? (
          <div>
            <Button
              type="button"
              variant="secondary"
              onClick={() => {
                setFailure(null);
                setNaming("new");
              }}
            >
              {t("add")}
            </Button>
          </div>
        ) : (
          <p className="text-muted-foreground text-sm">{t("failure.unsupported")}</p>
        )}
      </CardContent>
      {naming ? (
        <NameDialog
          passkey={naming === "new" ? null : naming}
          onClose={() => setNaming(null)}
          onSaved={() => {
            setNaming(null);
            refresh();
          }}
          onFailed={(error) => {
            setNaming(null);
            failed(error);
          }}
        />
      ) : null}
      {removing ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setRemoving(null))}>
          <DialogContent
            title={t("removeTitle", { name: removing.name })}
            description={t("removeBody")}
            closeLabel={t("cancel")}
          >
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={() => setRemoving(null)}>
                {t("cancel")}
              </Button>
              <Button
                type="button"
                variant="danger"
                disabled={remove.isPending}
                onClick={() => remove.mutate(removing)}
              >
                {t("remove")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </Card>
  );
}

function NameDialog({
  passkey,
  onClose,
  onSaved,
  onFailed,
}: {
  /** The passkey to rename, or null to add one. */
  passkey: Passkey | null;
  onClose: () => void;
  onSaved: () => void;
  onFailed: (error: unknown) => void;
}) {
  const t = useTranslations("account.passkeys");
  const withStepUp = useStepUp();
  const schema = useMemo(
    () => z.object({ name: z.string().trim().min(1, t("nameRequired")).max(80, t("nameLong")) }),
    [t],
  );
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { name: passkey?.name ?? "" },
  });

  async function submit(values: z.infer<typeof schema>) {
    try {
      if (passkey) await renamePasskey(passkey.id, values.name);
      else await withStepUp(() => registerPasskey(values.name));
      onSaved();
    } catch (error) {
      onFailed(error);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={passkey ? t("renameTitle") : t("addTitle")}
        {...(passkey ? {} : { description: t("addBody") })}
        closeLabel={t("cancel")}
      >
        <Form form={form} onSubmit={submit}>
          <FormField
            control={form.control}
            name="name"
            label={t("name")}
            render={(field) => (
              <Input autoComplete="off" placeholder={t("namePlaceholder")} autoFocus {...field} />
            )}
          />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={form.formState.isSubmitting}>
              {passkey ? t("save") : t("create")}
            </Button>
          </div>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
