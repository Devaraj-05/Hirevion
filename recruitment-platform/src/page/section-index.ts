import {
  Activity,
  AppWindow,
  Building2,
  ListChecks,
  Lock,
  type LucideIcon,
  Mail,
  MessageSquareText,
  MonitorDown,
  Scale,
  ScrollText,
  Sparkles,
} from "lucide-react";
import type messages from "../../messages/en-IN.json";

/** A page a section index describes (`routeHints.<key>` in the messages). */
export type IndexedKey = keyof typeof messages.routeHints;

/**
 * The icon of each page a section index (Platform, Settings) links to; its
 * one-line description is `routeHints.<titleKey>` in the messages (C8-13).
 */
export const INDEX_ICONS: Record<IndexedKey, LucideIcon> = {
  platformOrganizations: Building2,
  platformAi: Sparkles,
  platformSecurity: Lock,
  platformAppCatalog: AppWindow,
  platformDesktopReleases: MonitorDown,
  platformAudit: ScrollText,
  platformHealth: Activity,
  settingsInterviews: ListChecks,
  settingsCandidateFeedback: MessageSquareText,
  settingsEmails: Mail,
  settingsScoring: Scale,
};

/** Whether a route is one the indexes describe (and so has an icon and a hint). */
export function indexed(key: string): key is IndexedKey {
  return Object.hasOwn(INDEX_ICONS, key);
}
