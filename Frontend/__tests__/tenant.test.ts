import test from 'node:test';
import assert from 'node:assert/strict';
import { extractSubdomain } from '../lib/tenant.ts';

test('extractSubdomain extracts subdomain from workfloww.ai hostnames', () => {
  assert.equal(extractSubdomain('a.workfloww.ai'), 'a');
  assert.equal(extractSubdomain('ey.workfloww.ai'), 'ey');
  assert.equal(extractSubdomain('B.WORKFLOWW.AI:443'), 'b');
});

test('extractSubdomain extracts subdomain from *.localhost with or without port', () => {
  assert.equal(extractSubdomain('acme.localhost:3000'), 'acme');
  assert.equal(extractSubdomain('ey.localhost'), 'ey');
});

test('extractSubdomain extracts tenant prefix from preview vercel hostnames', () => {
  assert.equal(extractSubdomain('ey-preview.vercel.app'), 'ey');
});

test('extractSubdomain returns null for default, reserved, bare, or IP hosts', () => {
  assert.equal(extractSubdomain('lucid.workfloww.ai'), null);
  assert.equal(extractSubdomain('www.workfloww.ai'), null);
  assert.equal(extractSubdomain('workfloww.ai'), null);
  assert.equal(extractSubdomain('localhost:3000'), null);
  assert.equal(extractSubdomain('127.0.0.1:3000'), null);
  assert.equal(extractSubdomain(''), null);
  assert.equal(extractSubdomain(null), null);
});

test('extractSubdomain honors tenant/brand searchParams override and treats lucid as null', () => {
  assert.equal(extractSubdomain('localhost:3000', new URLSearchParams('tenant=acme')), 'acme');
  assert.equal(extractSubdomain('localhost:3000', new URLSearchParams('brand=EY')), 'ey');
  assert.equal(extractSubdomain('a.workfloww.ai', new URLSearchParams('tenant=lucid')), null);
});
