import { createClient, type SupabaseClient } from '@supabase/supabase-js';

// Server-side only Supabase client using the service-role key (or anon fallback).
// Do NOT import or invoke this module from client-side browser code.

let _cachedAdminClient: SupabaseClient | null = null;

function resolveSupabaseServerConfig(): { url: string; key: string } {
  if (typeof window !== 'undefined') {
    throw new Error('supabaseAdmin cannot be used in browser code.');
  }

  const url = (
    process.env.SUPABASE_URL ||
    process.env.NEXT_PUBLIC_SUPABASE_URL ||
    ''
  ).trim();

  const key = (
    process.env.SUPABASE_SERVICE_ROLE_KEY ||
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ||
    ''
  ).trim();

  if (!url) {
    throw new Error(
      'Missing Supabase URL: set NEXT_PUBLIC_SUPABASE_URL (or SUPABASE_URL) in Frontend/.env.'
    );
  }
  if (!key) {
    throw new Error(
      'Missing Supabase key: set SUPABASE_SERVICE_ROLE_KEY (or NEXT_PUBLIC_SUPABASE_ANON_KEY) in Frontend/.env.'
    );
  }

  return { url, key };
}

export function isSupabaseAdminConfigured(): boolean {
  if (typeof window !== 'undefined') return false;
  const url = (process.env.SUPABASE_URL || process.env.NEXT_PUBLIC_SUPABASE_URL || '').trim();
  const key = (
    process.env.SUPABASE_SERVICE_ROLE_KEY ||
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ||
    ''
  ).trim();
  return Boolean(url && key);
}

export function getSupabaseAdmin(): SupabaseClient {
  if (_cachedAdminClient) {
    return _cachedAdminClient;
  }
  const { url, key } = resolveSupabaseServerConfig();
  _cachedAdminClient = createClient(url, key, {
    auth: { persistSession: false },
  });
  return _cachedAdminClient;
}

export const supabaseAdmin: SupabaseClient = new Proxy({} as SupabaseClient, {
  get(_target, prop, receiver) {
    const client = getSupabaseAdmin();
    const value = Reflect.get(client, prop, receiver);
    return typeof value === 'function' ? value.bind(client) : value;
  },
});
