import { Markdown } from "@hirevion/ui";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { getTranslations } from "next-intl/server";
import { CareersFrame, CareersNotice } from "@/careers/frame";
import { JobList } from "@/careers/job-list";
import { filterQuery, one, type SearchParams } from "@/careers/query";
import { careersOrigin, getCareersPage } from "@/careers/server";

interface CareersPageProps {
  params: Promise<{ slug: string }>;
  searchParams: Promise<SearchParams>;
}

async function load({ params, searchParams }: CareersPageProps) {
  const [{ slug }, search] = await Promise.all([params, searchParams]);
  const answer = await getCareersPage(slug, filterQuery(search, one(search, "cursor")));
  return { search, answer };
}

export async function generateMetadata(props: CareersPageProps): Promise<Metadata> {
  const { search, answer } = await load(props);
  const t = await getTranslations("careers");
  if (!answer.ok) return { title: t(`${answer.reason}Title`), robots: { index: false } };
  const { slug, brand } = answer.data.organization;
  const company = brand.name;
  const canonical = `${await careersOrigin()}/careers/${slug}`;
  // A narrowed list is the same jobs again: search engines keep the whole one.
  const narrowed = filterQuery(search, one(search, "cursor")) !== "";
  return {
    title: { absolute: t("title", { company }) },
    description: t("describe", { company }),
    alternates: { canonical },
    robots: { index: !narrowed, follow: true },
    openGraph: { type: "website", title: t("title", { company }), url: canonical },
  };
}

/** An organisation's careers page (audit Q104, ADR-0151): who they are and their open jobs. */
export default async function CareersListPage(props: CareersPageProps) {
  const { search, answer } = await load(props);
  if (!answer.ok) {
    if (answer.reason === "missing") notFound();
    return <CareersNotice kind="failed" />;
  }
  const t = await getTranslations("careers");
  const { organization } = answer.data;
  return (
    <CareersFrame organization={organization}>
      <h1 className="text-balance font-semibold text-[1.875rem] leading-tight tracking-tight">
        {t("title", { company: organization.brand.name })}
      </h1>
      {organization.intro ? (
        <div className="mt-4 max-w-[72ch]">
          <Markdown source={organization.intro} idPrefix="about" />
        </div>
      ) : null}
      <div className="mt-8">
        <JobList page={answer.data} params={search} />
      </div>
    </CareersFrame>
  );
}
