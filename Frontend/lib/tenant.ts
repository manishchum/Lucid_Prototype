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
 * Extracts the tenant subdomain from a hostname or ?tenant= / ?brand= query param.
 * Returns null for default/reserved hosts (lucid.workfloww.ai, www, bare localhost, IPs).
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

  // Strip port if present (e.g. acme.localhost:3000 -> acme.localhost)
  const host = rawHost.split(":")[0];
  if (!host || host === "localhost" || /^\d{1,3}(\.\d{1,3}){3}$/.test(host)) {
    return null;
  }

  // Handle <subdomain>.localhost
  if (host.endsWith(".localhost")) {
    const sub = host.slice(0, -".localhost".length);
    if (!sub || sub.includes(".") || RESERVED_SUBDOMAINS.has(sub)) return null;
    return sub;
  }

  // Handle <subdomain>.workfloww.ai (and other 3+ label domains)
  const parts = host.split(".");
  if (host.endsWith(".vercel.app") && parts.length === 3) {
    const dashIdx = parts[0].indexOf("-");
    if (dashIdx > 0) {
      const prefix = parts[0].slice(0, dashIdx);
      if (prefix && !RESERVED_SUBDOMAINS.has(prefix)) return prefix;
    }
    return null;
  }

  if (parts.length >= 3) {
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
