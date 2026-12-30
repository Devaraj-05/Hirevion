import type { CareersSitemap } from "./server";

const ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };

function escaped(text: string): string {
  return text.replace(/[&<>"]/g, (character) => ESCAPES[character] ?? "");
}

export function sitemapXml(origin: string, slug: string, { jobs }: CareersSitemap): string {
  const page = `${origin}/careers/${encodeURIComponent(slug)}`;
  const urls = [
    `<url><loc>${escaped(page)}</loc></url>`,
    ...jobs.map(
      (job) =>
        `<url><loc>${escaped(`${page}/jobs/${job.id}`)}</loc>` +
        `<lastmod>${escaped(job.updated_at)}</lastmod></url>`,
    ),
  ];
  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ...urls,
    "</urlset>",
    "",
  ].join("\n");
}
