import { type ReactNode, StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "../App";
import { pickLocale } from "../i18n/i18n";
import { ErrorBoundary } from "../ui/error-boundary";
import { startBrowser } from "./runtime";
import { supportOf, surroundings } from "./support";
import { say } from "./texts";
import { Broken, OtherTab, Refused, Waiting } from "./ui/refusal";
import { SharePanel } from "./ui/share-panel";
import { UploadBar } from "./ui/upload-bar";
import "../styles.css";

/**
 * The interview in a browser (ADR-0164): the app's own screens, with the browser's side in place
 * of the desktop's Rust. Before any of them is drawn, the browser must be able to hold an
 * interview, and no other tab may be holding it.
 */

/** A reloaded page may still be letting go of the lock: only then is there another tab. */
const LOCK_WAIT_MS = 3_000;

const container = document.getElementById("root");
if (!container) throw new Error("browser.html is missing the #root element");
const root = createRoot(container);
const show = (page: ReactNode) => root.render(<StrictMode>{page}</StrictMode>);

/** Held until the page goes away: two tabs would spend each other's refresh tokens and number the
 * same recording twice. Waits for as long as another page has it, and goes on by itself then. */
async function onlyTab(held: () => void): Promise<void> {
  const late = window.setTimeout(held, LOCK_WAIT_MS);
  await new Promise<void>((resolve) => {
    void navigator.locks.request("hirevion-interview", () => {
      resolve();
      return new Promise<never>(() => undefined);
    });
  });
  window.clearTimeout(late);
}

async function begin(): Promise<void> {
  document.documentElement.lang = pickLocale(navigator.languages);
  document.title = say("document.title");
  const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  const support = supportOf(surroundings());
  if (support.refusal) {
    show(<Refused support={support} />);
    return;
  }
  show(<Waiting />);
  await onlyTab(() => show(<OtherTab />));
  try {
    await startBrowser();
  } catch (error) {
    console.warn("the page couldn't start", error);
    show(<Broken />);
    return;
  }
  show(
    <ErrorBoundary>
      <App />
      <SharePanel />
      <UploadBar />
    </ErrorBoundary>,
  );
}

void begin();
