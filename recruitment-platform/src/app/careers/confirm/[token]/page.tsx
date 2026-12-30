import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import { ConfirmApplication } from "@/careers/confirm-application";
import { CareersFrame, CareersNotice } from "@/careers/frame";
import { getConfirmation } from "@/careers/server";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("careers.confirm");
  return {
    title: { absolute: t("page") },
    robots: { index: false, follow: false },
    // The address holds the link's token: no other site is told it.
    referrer: "same-origin",
  };
}

/** Where the email's link leads. Opening it changes nothing, as mail programs open links by
 * themselves; the button does. */
export default async function CareersConfirmPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  const answer = await getConfirmation(token);
  if (!answer.ok && answer.reason === "failed") return <CareersNotice kind="failed" />;
  const t = await getTranslations("careers.confirm");
  return (
    <CareersFrame organization={null}>
      <div className="max-w-[72ch]">
        {answer.ok ? (
          <ConfirmApplication token={token} initial={answer.data} />
        ) : (
          <>
            <h1 className="font-semibold text-2xl tracking-tight">{t("goneTitle")}</h1>
            <p className="mt-2 text-muted-foreground">{t("goneText")}</p>
          </>
        )}
      </div>
    </CareersFrame>
  );
}
