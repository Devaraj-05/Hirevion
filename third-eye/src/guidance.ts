/**
 * Camera permission guidance for the two browsers the third eye supports (PRD §52): iOS
 * Safari 16.4+ (the first with Wake Lock) and Android Chrome. Other browsers are tried, with
 * general advice.
 */

export type BrowserKind = "ios-safari" | "ios-other" | "android-chrome" | "android-other" | "other";

export interface Browser {
  kind: BrowserKind;
  /** iOS's version (major, minor), when it's an iPhone or iPad. */
  ios: [number, number] | null;
  /** False for iOS before 16.4, whose Safari can't keep the screen on. */
  supported: boolean;
}

import { t } from "./i18n";

const IOS = /(?:iPhone|iPad|iPod).*? OS (\d+)_(\d+)/;

export function detectBrowser(userAgent: string): Browser {
  const ios = IOS.exec(userAgent);
  if (ios) {
    const version: [number, number] = [Number(ios[1]), Number(ios[2])];
    const safari = !/CriOS|FxiOS|EdgiOS|OPiOS/.test(userAgent);
    const supported = version[0] > 16 || (version[0] === 16 && version[1] >= 4);
    return { kind: safari ? "ios-safari" : "ios-other", ios: version, supported };
  }
  if (/Android/.test(userAgent)) {
    const chrome = /Chrome\//.test(userAgent) && !/SamsungBrowser|EdgA|OPR|Firefox/.test(userAgent);
    return { kind: chrome ? "android-chrome" : "android-other", ios: null, supported: true };
  }
  return { kind: "other", ios: null, supported: true };
}

export type PermissionState = "prompt" | "denied";

/** What to tell the candidate, before the browser asks or after they refused. */
export function cameraHelp(browser: Browser, state: PermissionState): string[] {
  const lines: string[] = [];
  if (!browser.supported) {
    lines.push(t("help.oldIos"));
  }
  if (state === "prompt") {
    lines.push(t("help.prompt"));
    if (browser.kind === "ios-other") {
      lines.push(t("help.openInSafari"));
    }
    return lines;
  }
  switch (browser.kind) {
    case "ios-safari":
    case "ios-other":
      lines.push(t("help.iosSettings"), t("help.iosSafariSettings"), t("help.reload"));
      break;
    case "android-chrome":
      lines.push(t("help.androidLock"), t("help.androidSettings"), t("help.reload"));
      break;
    default:
      lines.push(t("help.otherSettings"), t("help.otherBrowsers"));
  }
  return lines;
}
