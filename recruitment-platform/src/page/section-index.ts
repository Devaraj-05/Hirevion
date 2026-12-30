import {
  Activity,
  AppWindow,
  BookOpenText,
  Building,
  Building2,
  Cable,
  ChartNoAxesColumn,
  Eye,
  KeyRound,
  ListChecks,
  ListOrdered,
  Lock,
  type LucideIcon,
  Mail,
  MailCheck,
  Megaphone,
  MessageSquareMore,
  MessageSquareText,
  MonitorDown,
  Palette,
  Route,
  Scale,
  ScrollText,
  ShieldCheck,
  Sparkles,
  Timer,
  UsersRound,
  Webhook,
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
  settingsOrganization: Building,
  settingsBranding: Palette,
  settingsCareers: Megaphone,
  settingsSecurity: ShieldCheck,
  settingsUsage: ChartNoAxesColumn,
  settingsInterviews: ListChecks,
  settingsBriefing: BookOpenText,
  settingsRanking: ListOrdered,
  settingsRounds: Route,
  settingsProctoring: Eye,
  settingsCandidateFeedback: MessageSquareText,
  settingsEmails: Mail,
  settingsEmailDomain: MailCheck,
  settingsTexts: MessageSquareMore,
  settingsScoring: Scale,
  settingsRetention: Timer,
  settingsProtectedDetails: UsersRound,
  settingsAudit: ScrollText,
  settingsIntegrations: Cable,
  settingsApiKeys: KeyRound,
  settingsWebhooks: Webhook,
};

/** Whether a route is one the indexes describe (and so has an icon and a hint). */
export function indexed(key: string): key is IndexedKey {
  return Object.hasOwn(INDEX_ICONS, key);
}
