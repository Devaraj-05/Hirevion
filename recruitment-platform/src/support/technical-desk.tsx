"use client";

import { Button } from "@hirevion/ui";
import { Wrench } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { TechnicalDialog } from "./technical-dialog";

const PARAM = "technical";

/** Opens an interview's technical details over the page the reader is on (`?technical=<id>`, as
 * the notification's link does), and closes them again. */
export function useTechnicalDetails() {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const go = (interviewId: string | null) => {
    const query = new URLSearchParams(search);
    if (interviewId) query.set(PARAM, interviewId);
    else query.delete(PARAM);
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  };
  return { opened: search.get(PARAM), open: go, close: () => go(null) };
}

export function TechnicalDesk() {
  const { opened, close } = useTechnicalDetails();
  return opened ? <TechnicalDialog key={opened} interviewId={opened} onClose={close} /> : null;
}

/** The way to them from the interview's evaluation. */
export function TechnicalLink({ interviewId }: { interviewId: string }) {
  const t = useTranslations("technical");
  const { open } = useTechnicalDetails();
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
      <p className="text-muted-foreground">{t("linkHint")}</p>
      <Button size="sm" variant="secondary" onClick={() => open(interviewId)}>
        <Wrench aria-hidden />
        {t("open")}
      </Button>
    </div>
  );
}
