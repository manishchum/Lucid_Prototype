import test from 'node:test';
import assert from 'node:assert/strict';

process.env.NEXT_PUBLIC_SUPABASE_URL ??= 'https://example.supabase.co';
process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ??= 'test-anon-key';

const tenantServerModulePath = '../lib/tenant-server.ts';

test('getTenantBranding returns null when subdomain is null without calling rpc', async () => {
  const { getTenantBranding } = await import(tenantServerModulePath);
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
  const { getTenantBranding } = await import(tenantServerModulePath);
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
  const { getTenantBranding } = await import(tenantServerModulePath);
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
  const { getTenantBranding } = await import(tenantServerModulePath);
  const mockClient = {
    rpc: async () => ({ data: [], error: null }),
  };

  const result = await getTenantBranding('unknown', mockClient);
  assert.equal(result, null);
});

test('getTenantBranding returns null when rpc errors or throws', async () => {
  const { getTenantBranding } = await import(tenantServerModulePath);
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

test('getTenantBranding rejects unsafe logoUrl schemes and keeps safe ones', async () => {
  const { getTenantBranding } = await import(tenantServerModulePath);
  const unsafeClient = {
    rpc: async () => ({
      data: [
        {
          company_id: 'c3',
          name: 'Evil Corp',
          company_logo: 'javascript:alert(1)',
          subdomain: 'evil',
          domain: 'evil.com',
        },
      ],
      error: null,
    }),
  };
  const relativeClient = {
    rpc: async () => ({
      data: [
        {
          company_id: 'c4',
          name: 'EY',
          company_logo: '/images/icons/ey-logo.svg',
          subdomain: 'ey',
          domain: 'ey.com',
        },
      ],
      error: null,
    }),
  };

  const unsafeResult = await getTenantBranding('evil', unsafeClient);
  assert.equal(unsafeResult?.logoUrl, null);

  const relativeResult = await getTenantBranding('ey', relativeClient);
  assert.equal(relativeResult?.logoUrl, '/images/icons/ey-logo.svg');
});
