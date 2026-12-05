import { type ManifestRoute, ROUTES } from "@/auth/manifest";
import { can, type Session } from "@/auth/permissions";

/** The sidebar's pages: the manifest's navigation entries the session may open, in order. */
export function navRoutes(session: Session): ManifestRoute[] {
  return ROUTES.filter((route) => route.nav && can(session, route.permission));
}

export function isActive(pathname: string, path: string): boolean {
  return pathname === path || pathname.startsWith(`${path}/`);
}
