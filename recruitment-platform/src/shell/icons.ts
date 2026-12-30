import {
  Bell,
  Briefcase,
  ChartNoAxesColumn,
  CircleUser,
  ClipboardCheck,
  Inbox,
  type LucideIcon,
  Search,
  Settings,
  ShieldCheck,
  Users,
  Video,
} from "lucide-react";
import type { Section } from "@/auth/manifest";

export const SECTION_ICONS: Record<Section, LucideIcon> = {
  jobs: Briefcase,
  candidates: Search,
  interviews: Video,
  evaluation: ClipboardCheck,
  requests: Inbox,
  analytics: ChartNoAxesColumn,
  notifications: Bell,
  account: CircleUser,
  admin: Users,
  settings: Settings,
  platform: ShieldCheck,
};
