import {
  Activity,
  AppWindow,
  Building2,
  Lock,
  type LucideIcon,
  MonitorDown,
  ScrollText,
  Sparkles,
  Users,
} from "lucide-react";
import type messages from "../../messages/en-IN.json";

/** A page a section index describes (`routeHints.<key>` in the messages). */
export type IndexedKey = keyof typeof messages.routeHints;

/**
 * The icon of each page a section index (Platform) links to; its
 * one-line description is `routeHints.<titleKey>` in the messages (C8-13).
 */
export const INDEX_ICONS: Record<IndexedKey, LucideIcon> = {
  adminUsers: Users,
  platformOrganizations: Building2,
  platformAi: Sparkles,
  platformSecurity: Lock,
  platformAppCatalog: AppWindow,
  platformDesktopReleases: MonitorDown,
  platformAudit: ScrollText,
  platformHealth: Activity,
};

/** Whether a route is one the indexes describe (and so has an icon and a hint). */
export function indexed(key: string): key is IndexedKey {
  return Object.hasOwn(INDEX_ICONS, key);
}
