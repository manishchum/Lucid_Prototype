import test from 'node:test';
import assert from 'node:assert/strict';

const tenantModulePath = '../lib/tenant.ts';

test('extractSubdomain extracts subdomain from workfloww.ai hostnames', async () => {
  const { extractSubdomain } = await import(tenantModulePath);
  assert.equal(extractSubdomain('a.workfloww.ai'), 'a');
  assert.equal(extractSubdomain('ey.workfloww.ai'), 'ey');
  assert.equal(extractSubdomain('B.WORKFLOWW.AI:443'), 'b');
  assert.equal(extractSubdomain('acme.workfloww.ai.'), 'acme');
});

test('extractSubdomain extracts subdomain from *.localhost with or without port', async () => {
  const { extractSubdomain } = await import(tenantModulePath);
  assert.equal(extractSubdomain('acme.localhost:3000'), 'acme');
  assert.equal(extractSubdomain('ey.localhost'), 'ey');
});

test('extractSubdomain returns null for non-workfloww.ai 3-label hosts and generic vercel previews', async () => {
  const { extractSubdomain } = await import(tenantModulePath);
  assert.equal(extractSubdomain('my-app.vercel.app'), null);
  assert.equal(extractSubdomain('lucid-staging.asia-south2.run.app'), null);
  assert.equal(extractSubdomain('foo.ey.workfloww.ai'), null);
});

test('extractSubdomain returns null for default, reserved, bare, trailing-dot, or IP hosts', async () => {
  const { extractSubdomain } = await import(tenantModulePath);
  assert.equal(extractSubdomain('lucid.workfloww.ai'), null);
  assert.equal(extractSubdomain('www.workfloww.ai'), null);
  assert.equal(extractSubdomain('workfloww.ai'), null);
  assert.equal(extractSubdomain('workfloww.ai.'), null);
  assert.equal(extractSubdomain('localhost:3000'), null);
  assert.equal(extractSubdomain('127.0.0.1:3000'), null);
  assert.equal(extractSubdomain(''), null);
  assert.equal(extractSubdomain(null), null);
});

test('extractSubdomain honors tenant/brand searchParams override and treats lucid as null', async () => {
  const { extractSubdomain } = await import(tenantModulePath);
  assert.equal(extractSubdomain('localhost:3000', new URLSearchParams('tenant=acme')), 'acme');
  assert.equal(extractSubdomain('localhost:3000', new URLSearchParams('brand=EY')), 'ey');
  assert.equal(extractSubdomain('a.workfloww.ai', new URLSearchParams('tenant=lucid')), null);
});
