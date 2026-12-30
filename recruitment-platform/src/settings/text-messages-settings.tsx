"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Badge, IconButton, Input, Label, NativeSelect, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type ReactNode, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import { fieldErrors } from "@/data/problems";
import { NumberField, SwitchField } from "./fields";
import { SaveBar } from "./save-bar";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";
import {
  getTextSettings,
  saveTextSettings,
  type TextSettings,
  type TextToRegister,
  textSettingsKey,
} from "./text-messages-api";
import {
  bodyOf,
  chosen,
  configFields,
  draftOf,
  FIELDS,
  type ProviderName,
  perDayOf,
  type SmsProvider,
  type TextDraft,
  type WhatsappProvider,
} from "./text-messages-form";

type Set = (part: Partial<TextDraft>) => void;
type Errors = Record<string, string>;

/** Settings > Text messages (audit Q113, ADR-0153): who sends SMS and WhatsApp messages for the
 * organisation, what has to be approved first, and what they cost. */
export function TextMessagesSettings() {
  const t = useTranslations("settings.texts");
  const settings = useQuery({ queryKey: textSettingsKey, queryFn: getTextSettings });
  return (
    <SettingsPage intro={t("lead")} query={settings}>
      {(value) => <Form settings={value} />}
    </SettingsPage>
  );
}

function Form({ settings }: { settings: TextSettings }) {
  const t = useTranslations("settings.texts");
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(() => draftOf(settings));
  const [refused, setRefused] = useState<Errors>({});
  const set: Set = (part) => {
    setRefused({});
    setDraft((now) => ({ ...now, ...part }));
  };
  const save = useMutation({
    mutationFn: () => withStepUp(() => saveTextSettings(bodyOf(draft))),
    onSuccess: (saved) => {
      queryClient.setQueryData(textSettingsKey, saved);
      setDraft(draftOf(saved));
      toast.success(t("saved"), {});
    },
    onError: (error) => {
      const named = isApiProblem(error) ? fieldErrors(error) : {};
      if (Object.keys(named).length === 0) problems.show(error);
      else setRefused(named);
    },
  });
  const changed = JSON.stringify(bodyOf(draft)) !== JSON.stringify(bodyOf(draftOf(settings)));
  const perDay = perDayOf(draft);
  const wrong = perDay === null || Object.keys(refused).length > 0;
  return (
    <form
      method="post"
      noValidate
      autoComplete="off"
      className="grid gap-6"
      onSubmit={(event) => {
        event.preventDefault();
        setRefused({});
        if (changed && perDay !== null) save.mutate();
      }}
    >
      <SettingsSection title={t("sending")}>
        <SwitchField
          label={t("enabled")}
          hint={t("enabledHint")}
          checked={draft.enabled}
          onChange={(enabled) => set({ enabled })}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("sms")} error={refused.provider}>
            {(props) => (
              <NativeSelect
                {...props}
                value={draft.sms}
                onChange={(event) => set({ sms: event.target.value as SmsProvider | "" })}
                options={[
                  { value: "", label: t("nobody") },
                  { value: "msg91", label: t("providers.msg91") },
                  { value: "twilio", label: t("providers.twilio") },
                ]}
              />
            )}
          </Field>
          <Field label={t("whatsapp")}>
            {(props) => (
              <NativeSelect
                {...props}
                value={draft.whatsapp}
                onChange={(event) => set({ whatsapp: event.target.value as WhatsappProvider | "" })}
                options={[
                  { value: "", label: t("nobody") },
                  { value: "meta", label: t("providers.meta") },
                  { value: "twilio", label: t("providers.twilio") },
                ]}
              />
            )}
          </Field>
          <NumberField
            label={t("perDay")}
            hint={t("perDayHint")}
            value={draft.perDay}
            min={0}
            max={100_000}
            onChange={(value) => set({ perDay: value })}
            error={perDay === null ? t("perDayInvalid") : undefined}
          />
          <ConfigField
            name="company"
            draft={draft}
            set={set}
            errors={refused}
            placeholder={settings.company}
          />
        </div>
      </SettingsSection>
      {chosen(draft).map((provider) => (
        <Provider
          key={provider}
          provider={provider}
          settings={settings}
          draft={draft}
          set={set}
          errors={refused}
        />
      ))}
      {draft.sms ? (
        <SettingsSection title={t("india")} hint={t("indiaHint")}>
          <div className="grid gap-4 sm:grid-cols-2">
            <ConfigField name="dlt_entity_id" draft={draft} set={set} errors={refused} />
            <ConfigField name="dlt_header" draft={draft} set={set} errors={refused} />
          </div>
        </SettingsSection>
      ) : null}
      {draft.sms || draft.whatsapp ? (
        <>
          <SettingsSection title={t("textsTitle")} hint={t("textsHint")}>
            <ul className="grid divide-y divide-separator">
              {settings.texts.map((text) => (
                <TextRow key={text.purpose} text={text} draft={draft} set={set} errors={refused} />
              ))}
            </ul>
          </SettingsSection>
          <SettingsSection title={t("cost")} hint={t("costHint")}>
            <div className="grid gap-4 sm:grid-cols-3">
              <ConfigField name="currency" draft={draft} set={set} errors={refused} />
              {draft.sms ? (
                <ConfigField name="sms_price" draft={draft} set={set} errors={refused} />
              ) : null}
              {draft.whatsapp ? (
                <ConfigField name="whatsapp_price" draft={draft} set={set} errors={refused} />
              ) : null}
            </div>
            <Month month={settings.month} />
          </SettingsSection>
        </>
      ) : null}
      <SaveBar changed={changed} pending={save.isPending} problem={wrong} />
    </form>
  );
}

/** One provider: its account, its keys, and where it reports to. */
function Provider({
  provider,
  settings,
  draft,
  set,
  errors,
}: {
  provider: ProviderName;
  settings: TextSettings;
  draft: TextDraft;
  set: Set;
  errors: Errors;
}) {
  const t = useTranslations("settings.texts");
  const address = settings.report_addresses[provider];
  return (
    <SettingsSection title={t(`providers.${provider}`)} hint={t(`howTo.${provider}`)}>
      <div className="grid gap-4 sm:grid-cols-2">
        {configFields(draft, provider).map((name) => (
          <ConfigField key={name} name={name} draft={draft} set={set} errors={errors} />
        ))}
        {FIELDS[provider].keys.map((name) => (
          <Field
            key={name}
            label={t(`keys.${name}`)}
            hint={settings.keys_present.includes(name) ? t("keyKept") : t("keyHint")}
            error={errors[name]}
          >
            {(props) => (
              <Input
                {...props}
                type="password"
                autoComplete="new-password"
                value={draft.keys[name] ?? ""}
                maxLength={500}
                onChange={(event) => set({ keys: { ...draft.keys, [name]: event.target.value } })}
              />
            )}
          </Field>
        ))}
      </div>
      {address ? (
        <Copyable
          label={t("reportAddress")}
          value={address}
          hint={t(`reportHint.${provider}`, { header: settings.msg91_header })}
        />
      ) : null}
    </SettingsSection>
  );
}

/** One text: its words as they must be approved, and the numbers its approvals got. */
function TextRow({
  text,
  draft,
  set,
  errors,
}: {
  text: TextToRegister;
  draft: TextDraft;
  set: Set;
  errors: Errors;
}) {
  const t = useTranslations("settings.texts");
  const { purpose } = text;
  const change = (channel: "sms" | "whatsapp", name: string, value: string) => {
    const ids = draft.templates[channel]?.[purpose];
    set({
      templates: {
        ...draft.templates,
        [channel]: {
          ...draft.templates[channel],
          [purpose]: { id: "", dlt_id: "", language: "", ...ids, [name]: value },
        },
      },
    });
  };
  const id = (
    channel: "sms" | "whatsapp",
    name: "id" | "dlt_id" | "language",
    label: string,
    placeholder?: string,
  ) => (
    <Field label={label} error={errors[`templates.${channel}.${purpose}.${name}`]}>
      {(props) => (
        <Input
          {...props}
          value={draft.templates[channel]?.[purpose]?.[name] ?? ""}
          maxLength={200}
          spellCheck={false}
          placeholder={placeholder}
          onChange={(event) => change(channel, name, event.target.value)}
        />
      )}
    </Field>
  );
  return (
    <li className="grid gap-4 py-5 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-medium text-sm">{t(`purposes.${purpose}`)}</h3>
        {text.goes_to.length === 0 ? (
          <Badge tone="warning">{t("goesNowhere")}</Badge>
        ) : (
          text.goes_to.map((place) => (
            <Badge key={place} tone="success">
              {t(`goesTo.${place}`)}
            </Badge>
          ))
        )}
      </div>
      {draft.sms ? (
        <>
          <Copyable label={t("dltText")} value={text.dlt} />
          <div className="grid gap-4 sm:grid-cols-2">{id("sms", "dlt_id", t("dltId"))}</div>
        </>
      ) : null}
      {draft.sms === "msg91" ? (
        <>
          <Copyable label={t("msg91Text")} value={text.msg91} />
          <div className="grid gap-4 sm:grid-cols-2">{id("sms", "id", t("msg91Id"))}</div>
        </>
      ) : null}
      {draft.whatsapp ? (
        <>
          <Copyable label={t("whatsappText")} value={text.whatsapp} />
          <div className="grid gap-4 sm:grid-cols-2">
            {id("whatsapp", "id", t(draft.whatsapp === "meta" ? "metaName" : "contentSid"))}
            {draft.whatsapp === "meta" ? id("whatsapp", "language", t("language"), "en") : null}
          </div>
        </>
      ) : null}
    </li>
  );
}

function Month({ month }: { month: TextSettings["month"] }) {
  const t = useTranslations("settings.texts");
  const format = useFormatter();
  const costs = month.costs.map(({ currency, amount }) =>
    format.number(amount, { style: "currency", currency }),
  );
  return (
    <p className="text-sm">
      {t("month", { sent: month.sent, failed: month.failed })}
      {costs.length > 0 ? ` ${t("monthCost", { cost: costs.join(", ") })}` : null}
    </p>
  );
}

function ConfigField({
  name,
  draft,
  set,
  errors,
  placeholder,
}: {
  name: string;
  draft: TextDraft;
  set: Set;
  errors: Errors;
  placeholder?: string;
}) {
  const t = useTranslations("settings.texts");
  const key = name as "company";
  return (
    <Field
      label={t(`config.${key}`)}
      hint={t.has(`configHint.${key}`) ? t(`configHint.${key}`) : undefined}
      error={errors[name]}
    >
      {(props) => (
        <Input
          {...props}
          value={draft.config[name] ?? ""}
          maxLength={100}
          spellCheck={false}
          placeholder={placeholder}
          onChange={(event) => set({ config: { ...draft.config, [name]: event.target.value } })}
        />
      )}
    </Field>
  );
}

interface FieldProps {
  id: string;
  "aria-invalid": true | undefined;
  "aria-describedby": string | undefined;
}

function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint?: string | undefined;
  error?: string | undefined;
  children: (props: FieldProps) => ReactNode;
}) {
  const id = useId();
  const note = error ?? hint;
  return (
    <div className="grid content-start gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": note ? `${id}-note` : undefined,
      })}
      {note ? (
        <p
          id={`${id}-note`}
          className={error ? "text-danger text-xs" : "text-muted-foreground text-xs"}
        >
          {note}
        </p>
      ) : null}
    </div>
  );
}

function Copyable({ label, value, hint }: { label: string; value: string; hint?: string }) {
  const t = useTranslations("settings.texts");
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      toast.success(t("copied"), {});
    } catch {
      toast.error(t("copyFailed"), {});
    }
  }
  return (
    <div className="grid gap-1.5">
      <p className="font-medium text-sm">{label}</p>
      <div className="flex items-start gap-2 rounded-lg bg-muted p-3">
        <code className="min-w-0 flex-1 whitespace-pre-wrap break-words text-xs">{value}</code>
        <IconButton
          label={t("copy", { what: label })}
          icon={<Copy aria-hidden />}
          onClick={() => void copy()}
        />
      </div>
      {hint ? <p className="text-muted-foreground text-xs">{hint}</p> : null}
    </div>
  );
}
