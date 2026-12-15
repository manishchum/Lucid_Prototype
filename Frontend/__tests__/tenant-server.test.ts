import test from 'node:test';
import assert from 'node:assert/strict';

process.env.NEXT_PUBLIC_SUPABASE_URL ??= 'https://example.supabase.co';
process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ??= 'test-anon-key';

const { getTenantBranding } = await import('../lib/tenant-server.ts');

test('getTenantBranding returns null when subdomain is null without calling rpc', async () => {
  let called = false;
  const mockClient = {
    rpc: async () => {
      called = true;
      return { data: [], error: null };
    },
  };

  const result = await getTenantBranding(null, mockClient);
  assert.equal(result, null);
  assert.equal(called, false);
});

test('getTenantBranding maps matching company row to TenantBranding', async () => {
  let receivedArgs: Record<string, unknown> | undefined;
  const mockClient = {
    rpc: async (_fn: string, args: Record<string, unknown>) => {
      receivedArgs = args;
      return {
        data: [
          {
            company_id: 'c1',
            name: 'Acme Corp',
            company_logo: 'https://cdn/acme.png',
            subdomain: 'acme',
            domain: 'acme.com',
          },
        ],
        error: null,
      };
    },
  };

  const result = await getTenantBranding('ACME', mockClient);
  assert.deepEqual(receivedArgs, { p_subdomain: 'acme' });
  assert.deepEqual(result, {
    companyId: 'c1',
    name: 'Acme Corp',
    logoUrl: 'https://cdn/acme.png',
    subdomain: 'acme',
    domain: 'acme.com',
  });
});

test('getTenantBranding normalizes empty company_logo and domain to null', async () => {
  const mockClient = {
    rpc: async () => ({
      data: [
        {
          company_id: 'c2',
          name: 'Beta Inc',
          company_logo: '   ',
          subdomain: 'beta',
          domain: '',
        },
      ],
      error: null,
    }),
  };

  const result = await getTenantBranding('beta', mockClient);
  assert.deepEqual(result, {
    companyId: 'c2',
    name: 'Beta Inc',
    logoUrl: null,
    subdomain: 'beta',
    domain: null,
  });
});

test('getTenantBranding returns null when rpc returns empty array', async () => {
  const mockClient = {
    rpc: async () => ({ data: [], error: null }),
  };

  const result = await getTenantBranding('unknown', mockClient);
  assert.equal(result, null);
});

test('getTenantBranding returns null when rpc errors or throws', async () => {
  const errorClient = {
    rpc: async () => ({ data: null, error: new Error('db down') }),
  };
  const throwingClient = {
    rpc: async () => {
      throw new Error('network error');
    },
  };

  assert.equal(await getTenantBranding('acme', errorClient), null);
  assert.equal(await getTenantBranding('acme', throwingClient), null);
});
