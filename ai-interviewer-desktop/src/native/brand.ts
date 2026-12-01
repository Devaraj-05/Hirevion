import type { Organization } from "./commands";

const LOGO = /^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/]+=*$/;

/** The name candidates see (ADR-0060): the brand's, else the organisation's own. */
export function organizationLabel(organization: Organization): string {
  return organization.brand?.name || organization.name;
}

/** The logo the app fetched, only as the `data:` image it makes; anything else is dropped. */
export function organizationLogo(organization: Organization): string | null {
  const data = organization.logo_data;
  return data && LOGO.test(data) ? data : null;
}
