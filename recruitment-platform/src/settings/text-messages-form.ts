import type { TextKey, TextSettings, TextSettingsChanges } from "./text-messages-api";

/** What the page Settings > Text messages edits (ADR-0153). */

export type SmsProvider = NonNullable<TextSettings["sms_provider"]>;
export type WhatsappProvider = NonNullable<TextSettings["whatsapp_provider"]>;
export type ProviderName = SmsProvider | WhatsappProvider;

export interface TextDraft {
  enabled: boolean;
  sms: SmsProvider | "";
  whatsapp: WhatsappProvider | "";
  config: Record<string, string>;
  /** Only keys typed in now: those there are never come back from the server. */
  keys: Partial<Record<TextKey, string>>;
  templates: TextSettings["templates"];
  perDay: string;
}

/** What each provider needs. Which of the senders is asked for depends on what it sends. */
export const FIELDS: Record<ProviderName, { config: string[]; keys: TextKey[] }> = {
  twilio: { config: ["twilio_account_sid"], keys: ["twilio_auth_token"] },
  msg91: { config: ["msg91_sender"], keys: ["msg91_auth_key", "msg91_report_secret"] },
  meta: {
    config: ["meta_phone_number_id"],
    keys: ["meta_access_token", "meta_app_secret", "meta_verify_token"],
  },
};

export function draftOf(settings: TextSettings): TextDraft {
  return {
    enabled: settings.enabled,
    sms: settings.sms_provider ?? "",
    whatsapp: settings.whatsapp_provider ?? "",
    config: settings.config,
    keys: {},
    templates: settings.templates,
    perDay: String(settings.per_day),
  };
}

/** Each provider chosen, once. */
export function chosen(draft: TextDraft): ProviderName[] {
  return [...new Set([draft.sms, draft.whatsapp].filter((one) => one !== ""))];
}

export function configFields(draft: TextDraft, provider: ProviderName): string[] {
  const fields = [...FIELDS[provider].config];
  if (provider === "twilio") {
    if (draft.sms === "twilio") fields.push("twilio_sms_from");
    if (draft.whatsapp === "twilio") fields.push("twilio_whatsapp_from");
  }
  return fields;
}

export function perDayOf(draft: TextDraft): number | null {
  const value = Number(draft.perDay);
  return draft.perDay.trim() !== "" && Number.isInteger(value) && value >= 0 && value <= 100_000
    ? value
    : null;
}

export function bodyOf(draft: TextDraft): TextSettingsChanges {
  return {
    enabled: draft.enabled,
    sms_provider: draft.sms || null,
    whatsapp_provider: draft.whatsapp || null,
    config: draft.config,
    templates: draft.templates,
    keys: Object.fromEntries(Object.entries(draft.keys).filter(([, value]) => value.trim() !== "")),
    per_day: perDayOf(draft) ?? 0,
  };
}
