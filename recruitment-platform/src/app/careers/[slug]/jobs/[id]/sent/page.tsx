import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getLocale, getTranslations } from "next-intl/server";
import { CareersFrame, CareersNotice } from "@/careers/frame";
import { getCareersJob } from "@/careers/server";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("careers");
  return { title: { absolute: t("sent.title") }, robots: { index: false, follow: false } };
}

/** After the form was sent. It says the same to everyone, so it doesn't tell who has applied. */
export default async function CareersSentPage({
  params,
}: {
  params: Promise<{ slug: string; id: string }>;
}) {
  const { slug, id } = await params;
  const answer = await getCareersJob(slug, id, await getLocale());
  if (!answer.ok) {
    if (answer.reason === "missing") notFound();
    return <CareersNotice kind="failed" />;
  }
  const t = await getTranslations("careers");
  const { organization, job } = answer.data;
  return (
    <CareersFrame organization={organization}>
      <h1 className="font-semibold text-[1.875rem] leading-tight tracking-tight">
        {t("sent.title")}
      </h1>
      <div className="mt-4 grid max-w-[72ch] gap-3">
        <p>{t("sent.text", { job: job.title })}</p>
        <p className="text-muted-foreground">{t("sent.missing")}</p>
        <p className="text-sm">
          <Link
            href={`/careers/${organization.slug}`}
            className="inline-flex min-h-6 items-center text-primary underline"
          >
            {t("home", { company: organization.brand.name })}
          </Link>
        </p>
      </div>
    </CareersFrame>
  );
}
