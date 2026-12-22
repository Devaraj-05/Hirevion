import type { AppsToClose, AppToClose, Organization } from "../native/commands";

/**
 * The apps that hold Start back, as the candidate sees them (C8-42, owner 2026-12-18: "name
 * every app that holds Start"). Only apps running on this computer are named, never the
 * interview's rules: a blocked app and any other open window are listed together, so the list
 * never says which of them the policy blocks. Windowless apps the policy blocks (a tray app, a
 * service) are listed on their own, because they are quit differently.
 */
export interface ListedApp {
  /** The process name without `.exe`, with its own capitals. */
  name: string;
  /** Its window's title, to recognise it by, when it says more than the name. */
  title: string | null;
}

export interface AppList {
  windows: ListedApp[];
  background: ListedApp[];
}

/** How long a window title may run before it is cut. */
const TITLE_MAX = 60;

export function displayName(processName: string): string {
  return processName.replace(/\.exe$/i, "");
}

function shownTitle(name: string, title: string | null): string | null {
  const text = title?.trim() ?? "";
  if (!text || text.toLowerCase() === name.toLowerCase()) return null;
  return text.length > TITLE_MAX ? `${text.slice(0, TITLE_MAX - 1)}…` : text;
}

function listed(apps: readonly AppToClose[], skip: ReadonlySet<string> = new Set()): ListedApp[] {
  const byName = new Map<string, ListedApp>();
  for (const app of apps) {
    const name = displayName(app.name);
    const key = name.toLowerCase();
    if (skip.has(key)) continue;
    const title = shownTitle(name, app.window_title);
    const known = byName.get(key);
    if (!known) byName.set(key, { name, title });
    else if (!known.title && title) known.title = title;
  }
  return [...byName.values()].sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { sensitivity: "base" }),
  );
}

export function appList(apps: AppsToClose): AppList {
  const windows = listed([...apps.blocked, ...apps.open]);
  const named = new Set(windows.map((app) => app.name.toLowerCase()));
  return { windows, background: listed(apps.background, named) };
}

/** Who the candidate can write to when an app won't close: the company they know, by its brand
 * name, at its support address. */
export interface SupportContact {
  company: string;
  email: string;
}

export function supportContact(organization: Organization | undefined): SupportContact | null {
  const email = organization?.support_email?.trim();
  if (!organization || !email) return null;
  return { company: organization.brand?.name || organization.name, email };
}
