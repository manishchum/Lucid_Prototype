import type { TenantBranding } from "./tenant";

interface RpcResponse<T> {
  data: T | null;
  error: unknown;
}

export interface SupabaseRpcClient {
  rpc: (
    fn: string,
    args: Record<string, unknown>
  ) => PromiseLike<RpcResponse<CompanyBrandingRow[]>> | RpcResponse<CompanyBrandingRow[]>;
}

interface CompanyBrandingRow {
  company_id: string;
  name: string | null;
  company_logo: string | null;
  subdomain: string;
  domain: string | null;
}

function normalizeOptional(value: string | null | undefined): string | null {
  const trimmed = value?.trim();
  return trimmed ? trimmed : null;
}

function sanitizeLogoUrl(value: string | null | undefined): string | null {
  const trimmed = value?.trim();
  if (!trimmed) return null;

  // Allow relative paths (not protocol-relative //), http(s), or data:image/*
  if (trimmed.startsWith("/") && !trimmed.startsWith("//")) {
    return trimmed;
  }
  if (/^data:image\/[a-z0-9.+-]+;base64,/i.test(trimmed)) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      return trimmed;
    }
  } catch {
    return null;
  }
  return null;
}

/**
 * Server-side lookup of public company branding by subdomain.
 * Returns null for default/unknown subdomains or on lookup failure (falls back to Lucid).
 */
export async function getTenantBranding(
  subdomain: string | null,
  client?: SupabaseRpcClient
): Promise<TenantBranding | null> {
  const normalizedSubdomain = subdomain?.trim().toLowerCase();
  if (!normalizedSubdomain) return null;

  try {
    const rpcClient: SupabaseRpcClient =
      client ?? ((await import("./supabaseAdmin")).supabaseAdmin as unknown as SupabaseRpcClient);

    const { data, error } = await rpcClient.rpc("get_company_branding_by_subdomain", {
      p_subdomain: normalizedSubdomain,
    });

    if (error || !Array.isArray(data) || data.length === 0) {
      if (error) {
        console.error("[tenant-server] Failed to load tenant branding:", error);
      }
      return null;
    }

    const row = data[0];
    if (!row?.company_id) return null;

    return {
      companyId: row.company_id,
      name: normalizeOptional(row.name) ?? row.subdomain,
      logoUrl: sanitizeLogoUrl(row.company_logo),
      subdomain: row.subdomain,
      domain: normalizeOptional(row.domain),
    };
  } catch (err) {
    console.error("[tenant-server] Unexpected error loading tenant branding:", err);
    return null;
  }
}
