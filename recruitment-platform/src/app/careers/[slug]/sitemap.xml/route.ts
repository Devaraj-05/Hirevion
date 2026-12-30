import { careersOrigin, getCareersSitemap } from "@/careers/server";
import { sitemapXml } from "@/careers/sitemap";

/** One organisation's careers page and its open jobs, for search engines (ADR-0151). */
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ slug: string }> },
): Promise<Response> {
  const { slug } = await params;
  const answer = await getCareersSitemap(slug);
  if (!answer.ok) return new Response(null, { status: answer.reason === "missing" ? 404 : 503 });
  return new Response(sitemapXml(await careersOrigin(), slug, answer.data), {
    headers: { "content-type": "application/xml; charset=utf-8" },
  });
}
