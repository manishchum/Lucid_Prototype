/* SCORM-only worker. It never writes video_url and never dispatches existing video modes. */
require('../env').loadWorkerEnv();

const { createClient } = require('@supabase/supabase-js');
const fetch = require('node-fetch');

const supabase = createClient(
  process.env.NEXT_PUBLIC_SUPABASE_URL || process.env.SUPABASE_URL || '',
  process.env.SUPABASE_SERVICE_ROLE_KEY || ''
);
const API_BASE = String(process.env.NEXT_PUBLIC_BACKEND_URL || '').replace(/\/$/, '');
const INTERNAL_TOKEN = process.env.AI_GATEWAY_INTERNAL_TOKEN || '';
const POLL_MS = Number(process.env.SCORM_WORKER_POLL_INTERVAL_MS || 120000);
const ACTIVE = ['pending', 'in-progress'];

function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }

async function startAndWait(row, training) {
  const response = await fetch(`${API_BASE}/api/scorm-video/start`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Worker-Internal-Token': INTERNAL_TOKEN,
      'X-User-ID': training.uploaded_by,
      'X-Company-ID': training.company_id,
    },
    body: JSON.stringify({ processed_module_id: row.processed_module_id, avatar_mode: 'simli_avatar' }),
    timeout: 60000,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(`SCORM start failed (${response.status}): ${payload.detail || payload.error || 'unknown error'}`);
  const jobId = payload.job_id;
  if (!jobId) throw new Error('SCORM start did not return job_id');

  for (;;) {
    await sleep(15000);
    const statusResponse = await fetch(`${API_BASE}/api/scorm-video/status/${jobId}`, {
      headers: { 'X-Worker-Internal-Token': INTERNAL_TOKEN, 'X-User-ID': training.uploaded_by, 'X-Company-ID': training.company_id },
      timeout: 60000,
    });
    const status = await statusResponse.json().catch(() => ({}));
    if (String(status.status).toLowerCase() === 'completed') return status;
    if (String(status.status).toLowerCase() === 'failed') throw new Error(status.error || 'SCORM generation failed');
  }
}

async function findNextRow() {
  const jobs = await supabase.from('content_jobs').select('module_id').in('status', ACTIVE).order('created_at', { ascending: true }).limit(50);
  if (jobs.error) throw jobs.error;
  const moduleIds = [...new Set((jobs.data || []).map(row => row.module_id).filter(Boolean))];
  if (!moduleIds.length) return null;

  const rows = await supabase.from('processed_modules')
    .select('processed_module_id, original_module_id, content, scorm_package_url')
    .in('original_module_id', moduleIds)
    .not('content', 'is', null).neq('content', '')
    .is('scorm_package_url', null).order('created_at', { ascending: true }).limit(50);
  if (rows.error) throw rows.error;

  for (const row of rows.data || []) {
    const training = await supabase.from('training_modules').select('company_id, uploaded_by').eq('module_id', row.original_module_id).maybeSingle();
    if (training.error || !training.data) continue;
    const company = await supabase.from('companies').select('subscription_addons').eq('company_id', training.data.company_id).maybeSingle();
    const addons = company.data && Array.isArray(company.data.subscription_addons) ? company.data.subscription_addons : [];
    if (addons.includes('lucid_studio_video_scorm')) return { row, training: training.data };
  }
  return null;
}

async function processOne() {
  const next = await findNextRow();
  if (!next) return false;
  console.log(`[SCORM WORKER] Processing ${next.row.processed_module_id}`);
  await startAndWait(next.row, next.training);
  return true;
}

async function pollLoop() {
  console.log('[SCORM WORKER] Polling for SCORM-enabled modules...');
  for (;;) {
    try { await processOne(); } catch (error) { console.error('[SCORM WORKER] Job failed:', error.message || error); }
    await sleep(POLL_MS);
  }
}

if (require.main === module) pollLoop().catch(error => { console.error(error); process.exit(1); });
module.exports = { findNextRow, processOne, pollLoop };
