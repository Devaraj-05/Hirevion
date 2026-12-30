import { existsSync, readFileSync, renameSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

/**
 * The interview for a browser (ADR-0164): the same screens as the app, built a second time with
 * the browser's side behind the commands. Nothing of Tauri is in this build, and nothing of
 * `src/browser` is in the app's.
 *
 * `pnpm build:browser` writes it into the web app's public folder, which serves it on the
 * candidates' host at /interview/. `pnpm dev:browser` serves it by itself on port 1421, with the
 * API behind it.
 */

const root = path.dirname(fileURLToPath(import.meta.url));
const browser = path.join(root, "src", "browser");
const out = path.resolve(root, "..", "recruitment-platform", "public", "interview");

/** The app's modules that a browser has its own for. */
const OTHERS = new Map([
  [path.join(root, "src", "checks", "advice"), path.join(browser, "advice.ts")],
  [path.join(root, "src", "recording", "recorder"), path.join(browser, "media-recording.ts")],
]);

type Texts = { [key: string]: string | Texts };

/** `over` laid on `base`. A key the screens don't have would never be read, so it is an error. */
function merged(base: Texts, over: Texts, at = ""): Texts {
  const result = { ...base };
  for (const [key, value] of Object.entries(over)) {
    const before = base[key];
    if (before === undefined || typeof before !== typeof value) {
      throw new Error(`src/browser/texts: the screens have no text "${at}${key}"`);
    }
    result[key] =
      typeof value === "string" ? value : merged(before as Texts, value, `${at}${key}.`);
  }
  return result;
}

const read = (file: string) => JSON.parse(readFileSync(file, "utf8")) as Texts;

function browserSide(): Plugin {
  return {
    name: "hirevion-browser-side",
    enforce: "pre",
    resolveId(source, importer) {
      if (!importer || !source.startsWith(".")) return null;
      return OTHERS.get(path.resolve(path.dirname(importer), source)) ?? null;
    },
    load(id) {
      const file = path.normalize(id.split("?")[0] ?? id);
      if (path.dirname(file) !== path.join(root, "src", "i18n") || !file.endsWith(".json")) {
        return null;
      }
      const words = path.join(browser, "texts", path.basename(file));
      if (!existsSync(words)) return null;
      this.addWatchFile(words);
      return JSON.stringify(merged(read(file), read(words).app as Texts));
    },
    // Served as a folder, so the page is its index.
    closeBundle() {
      const page = path.join(out, "browser.html");
      if (existsSync(page)) renameSync(page, path.join(out, "index.html"));
    },
  };
}

export default defineConfig({
  root,
  base: "/interview/",
  plugins: [browserSide(), react(), tailwindcss()],
  resolve: {
    alias: [
      { find: /^@tauri-apps\/api\/(core|event|window)$/, replacement: `${browser}/tauri/$1.ts` },
    ],
  },
  server: {
    port: 1421,
    strictPort: true,
    proxy: { "/api": { target: process.env.HV_API_INTERNAL_URL ?? "http://127.0.0.1:8000" } },
  },
  optimizeDeps: {
    include: ["@mediapipe/tasks-vision", "mediabunny", "livekit-client"],
  },
  build: {
    outDir: out,
    emptyOutDir: true,
    // Safari 17 and what else is supported (`src/browser/support.ts`).
    target: ["chrome120", "edge120", "firefox121", "safari17"],
    rolldownOptions: { input: path.join(root, "browser.html") },
  },
  worker: { format: "es" },
});
