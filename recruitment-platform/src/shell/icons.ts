import { Briefcase, CircleUser, type LucideIcon, ShieldCheck, Users, Video } from "lucide-react";
import type { Section } from "@/auth/manifest";

export const SECTION_ICONS: Record<Section, LucideIcon> = {
  jobs: Briefcase,
  interviews: Video,
  account: CircleUser,
  admin: Users,
  platform: ShieldCheck,
};
