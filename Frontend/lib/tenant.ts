/**
 * Multi-tenant branding types and subdomain extraction helpers.
 * Used on / and /login to resolve the company tenant from the request hostname.
 */

export interface TenantBranding {
  companyId: string;
  name: string;
  logoUrl: string | null;
  subdomain: string;
  domain: string | null;
}

const RESERVED_SUBDOMAINS = new Set(["lucid", "www"]);

/**
 * Extracts the tenant subdomain from a *.workfloww.ai or *.localhost hostname,
 * or from ?tenant= / ?brand= query params.
 * Returns null for default/reserved hosts (lucid.workfloww.ai, www, bare localhost, IPs, and unrelated domains).
 */
export function extractSubdomain(
  hostname?: string | null,
  searchParams?: URLSearchParams | null
): string | null {
  if (searchParams) {
    const param = (searchParams.get("tenant") || searchParams.get("brand") || "")
      .trim()
      .toLowerCase();
    if (param === "lucid") return null;
    if (param) return param;
  }

  const rawHost = (
    hostname ||
    (typeof window !== "undefined" ? window.location.hostname : "")
  )
    .trim()
    .toLowerCase();

  if (!rawHost) return null;

  // Strip port and optional trailing FQDN dot (e.g. acme.localhost:3000 -> acme.localhost)
  const host = rawHost.split(":")[0].replace(/\.$/, "");
  if (!host || host === "localhost" || /^\d{1,3}(\.\d{1,3}){3}$/.test(host)) {
    return null;
  }

  // Handle <sub>.localhost
  if (host.endsWith(".localhost")) {
    const sub = host.slice(0, -".localhost".length);
    if (!sub || sub.includes(".") || RESERVED_SUBDOMAINS.has(sub)) return null;
    return sub;
  }

  // Handle <sub>.workfloww.ai (exactly 3 labels)
  if (host.endsWith(".workfloww.ai")) {
    const parts = host.split(".");
    if (parts.length !== 3) return null;
    const sub = parts[0];
    if (!sub || RESERVED_SUBDOMAINS.has(sub)) return null;
    return sub;
  }

  return null;
}

/**
 * @deprecated Use extractSubdomain() + getTenantBranding() instead.
 */
export function isEYTenant(
  hostname?: string | null,
  searchParams?: URLSearchParams | null
): boolean {
  const envTenant = (process.env.NEXT_PUBLIC_TENANT || process.env.NEXT_PUBLIC_BRAND || "").toLowerCase();
  if (envTenant === "ey") return true;
  return extractSubdomain(hostname, searchParams) === "ey";
}
