"use client";

import { Button } from "@hirevion/ui";
import { Check, Copy } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import type { MfaSetup } from "@/auth/api";

/**
 * What sign-in and Account share for two-step verification (ADR-0086): the set-up's QR code and
 * key, and the recovery codes shown once.
 */

/** The key in groups of four, as authenticator apps show and accept it. */
export function groupKey(secret: string): string {
  return secret.match(/.{1,4}/g)?.join(" ") ?? secret;
}

/** The QR code (the API's SVG, shown as an image so nothing in it can run) and the key. */
export function SetupKey({ setup }: { setup: MfaSetup }) {
  const t = useTranslations("mfa");
  return (
    <div className="flex flex-col items-start gap-3 sm:flex-row sm:items-center">
      {/* biome-ignore lint/performance/noImgElement: a QR code the API draws for this set-up; there is nothing for Next.js to optimise */}
      <img
        src={`data:image/svg+xml,${encodeURIComponent(setup.qr_svg)}`}
        alt={t("qr")}
        width={176}
        height={176}
        className="size-44 shrink-0 rounded-md bg-white p-1"
      />
      <div className="flex min-w-0 flex-col gap-1 text-sm">
        <p className="text-muted-foreground">{t("keyIntro")}</p>
        <code className="break-all font-mono text-base tracking-wide">
          {groupKey(setup.secret)}
        </code>
      </div>
    </div>
  );
}

/** The recovery codes, each usable once, with a way to copy them all. */
export function RecoveryCodes({ codes }: { codes: string[] }) {
  const t = useTranslations("mfa");
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(codes.join("\n"));
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="flex flex-col gap-3">
      <p className="text-muted-foreground text-sm">{t("codesIntro")}</p>
      <ul className="grid grid-cols-2 gap-x-6 gap-y-1 rounded-md border border-border bg-surface-muted px-4 py-3 font-mono text-sm tabular-nums">
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ul>
      <div>
        <Button type="button" variant="secondary" onClick={copy}>
          {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
          {copied ? t("copied") : t("copy")}
        </Button>
      </div>
    </div>
  );
}
