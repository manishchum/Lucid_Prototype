/*
  Worker-side video generation for processed_modules.

  One-off usage:
    node worker/api/generate-module-video.js --processed <processed_module_id>
    node worker/api/generate-module-video.js --module <original_module_id>

  Continuous polling:
    node worker/api/generate-module-video.js --poll
*/

require('../env').loadWorkerEnv();

const { createClient } = require('@supabase/supabase-js');
const fetch = require('node-fetch');

const SUPABASE_URL = process.env.NEXT_PUBLIC_SUPABASE_URL || process.env.SUPABASE_URL || '';
const SUPABASE_SERVICE_KEY = process.env.SUPABASE_SERVICE_ROLE_KEY || '';
const WORKER_INTERNAL_TOKEN = process.env.AI_GATEWAY_INTERNAL_TOKEN || '';

function normalizeBaseUrl(value) {
  return (value || '').trim().replace(/\/$/, '');
}

function uniqueNonEmpty(values) {
  const seen = new Set();
  const out = [];

  for (const value of values) {
    const normalized = normalizeBaseUrl(value);
    if (!normalized || seen.has(normalized)) continue;
    seen.add(normalized);
    out.push(normalized);
  }

  return out;
}

const API_BASE_URLS = uniqueNonEmpty([
  process.env.NEXT_PUBLIC_BACKEND_URL,
]);

const POLL_INTERVAL_MS = Number(process.env.VIDEO_WORKER_POLL_INTERVAL_MS || 120000);
const MIN_CONTENT_LENGTH = Number(process.env.VIDEO_WORKER_MIN_CONTENT_LENGTH || 1);
const VIDEO_RECOVERY_WAIT_MS = Number(process.env.VIDEO_WORKER_RECOVERY_WAIT_MS || 1800000);
const VIDEO_RECOVERY_POLL_MS = Number(process.env.VIDEO_WORKER_RECOVERY_POLL_MS || 15000);

if (!SUPABASE_URL || !SUPABASE_SERVICE_KEY) {
  console.error('[VIDEO WORKER] FATAL: Supabase env vars are missing.');
  process.exit(1);
}

if (API_BASE_URLS.length === 0) {
  console.error('[VIDEO WORKER] FATAL: Set one of VIDEO_WORKER_API_BASE_URL, NEXT_PUBLIC_BACKEND_URL, BACKEND_URL, INTERNAL_API_BASE_URL.');
  process.exit(1);
}

console.log('[VIDEO WORKER] API base URL candidates:', API_BASE_URLS.join(' | '));

const supabase = createClient(SUPABASE_URL, SUPABASE_SERVICE_KEY);
const ACTIVE_JOB_STATUSES = ['pending', 'in-progress'];

const moduleAddonCache = new Map();

function normalizeAddonKey(addon) {
  return String(addon || '').trim().toLowerCase().replace(/[-\s]+/g, '_');
}

async function getCompanySubscriptionAddonsForModule(moduleId) {
  if (!moduleId) return new Set();
  const cached = moduleAddonCache.get(moduleId);
  if (cached && cached.expiresAt > Date.now()) {
    return cached.addons;
  }

  const { data: trainingModule, error: trainingError } = await supabase
    .from('training_modules')
    .select('company_id')
    .eq('module_id', moduleId)
    .single();

  if (trainingError || !trainingModule?.company_id) {
    return new Set();
  }

  const { data: company, error: companyError } = await supabase
    .from('companies')
    .select('subscription_addons')
    .eq('company_id', trainingModule.company_id)
    .single();

  if (companyError || !company) {
    return new Set();
  }

  const addons = new Set(
    (Array.isArray(company?.subscription_addons) ? company.subscription_addons : [])
      .map(normalizeAddonKey)
      .filter(Boolean)
  );

  moduleAddonCache.set(moduleId, { addons, expiresAt: Date.now() + 60000 });
  return addons;
}

async function moduleSupportsAddon(moduleId, addon) {
  const addons = await getCompanySubscriptionAddonsForModule(moduleId);
  return addons.has(normalizeAddonKey(addon));
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function hasNonEmptyString(value) {
  return typeof value === 'string' && value.trim().length > 0;
}

function needsVideo(row) {
  return !hasNonEmptyString(row.video_url);
}

function isEligible(row) {
  const content = typeof row.content === 'string' ? row.content.trim() : '';
  return content.length >= MIN_CONTENT_LENGTH && needsVideo(row);
}

async function fetchVideoStateFromDb(processedModuleId) {
  const { data, error } = await supabase
    .from('processed_modules')
    .select('video_url, video_status, video_error')
    .eq('processed_module_id', processedModuleId)
    .single();

  if (error || !data) return null;
  return data;
}

async function waitForVideoUrlInDb(processedModuleId, waitMs = VIDEO_RECOVERY_WAIT_MS, pollMs = VIDEO_RECOVERY_POLL_MS) {
  const started = Date.now();
  while (Date.now() - started < waitMs) {
    await sleep(pollMs);
    const state = await fetchVideoStateFromDb(processedModuleId);
    if (!state) continue;
    if (hasNonEmptyString(state.video_url)) return state.video_url;
    if (String(state.video_status || '').toLowerCase() === 'failed') {
      throw new Error(`Basic video generation failed in DB: ${state.video_error || 'unknown error'}`);
    }
  }
  return null;
}

async function hasInteractiveVideoAddon(companyId) {
  const { data, error } = await supabase
    .from('companies')
    .select('subscription_addons')
    .eq('company_id', companyId)
    .maybeSingle();

  if (error || !data) return false;
  let addons = data.subscription_addons;
  if (typeof addons === 'string') {
    try {
      addons = JSON.parse(addons);
    } catch {
      addons = [];
    }
  }
  return Array.isArray(addons) && addons.includes('interactive_video');
}

async function hasScormVideoAddon(companyId) {
  const { data, error } = await supabase
    .from('companies')
    .select('subscription_addons')
    .eq('company_id', companyId)
    .maybeSingle();

  if (error || !data) return false;
  const addons = Array.isArray(data.subscription_addons) ? data.subscription_addons : [];
  return addons.includes('lucid_studio_video_scorm');
}

async function waitForInteractiveVideoJob(jobId, processedModuleId, waitMs = VIDEO_RECOVERY_WAIT_MS, pollMs = VIDEO_RECOVERY_POLL_MS) {
  const started = Date.now();
  while (Date.now() - started < waitMs) {
    await sleep(pollMs);
    const { data, error } = await supabase
      .from('interactive_video_jobs')
      .select('status, error')
      .eq('id', jobId)
      .maybeSingle();

    if (error || !data) continue;
    const status = String(data.status || '').toLowerCase();
    if (status === 'completed') {
      return true;
    }
    if (status === 'failed') {
      throw new Error(`Interactive video job ${jobId} failed for ${processedModuleId}: ${data.error || 'unknown error'}`);
    }
  }
  throw new Error(`Interactive video job ${jobId} timed out waiting for completion.`);
}

async function callInteractiveVideoGeneration(processedModuleId, companyId, userId) {
  // Skip if course manifest already exists
  const { data: existingCourse } = await supabase
    .from('interactive_video_courses')
    .select('id')
    .eq('processed_module_id', processedModuleId)
    .maybeSingle();

  if (existingCourse) {
    console.log(`[VIDEO WORKER] Interactive video already exists for ${processedModuleId}; skipping.`);
    return { ok: true, skipped: true, interactive: true };
  }

  console.log(`[VIDEO WORKER] Requesting interactive video generation for ${processedModuleId}`);
  let lastError = null;

  for (const baseUrl of API_BASE_URLS) {
    const url = `${baseUrl}/api/interactive-video/start`;
    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Worker-Internal-Token': WORKER_INTERNAL_TOKEN,
          'X-User-ID': userId,
          'X-Company-ID': companyId,
        },
        body: JSON.stringify({
          processed_module_id: processedModuleId,
          force_regenerate: false,
        }),
        timeout: 60 * 1000,
      });

      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}: ${payload?.detail || payload?.error || 'Failed to start interactive video'}`);
      }

      const jobId = payload?.job_id;
      if (!jobId) {
        throw new Error('Interactive video start returned no job_id.');
      }

      console.log(`[VIDEO WORKER] Interactive video job ${jobId} started for ${processedModuleId}. Polling status...`);
      await waitForInteractiveVideoJob(jobId, processedModuleId);
      console.log(`[VIDEO WORKER] Interactive video done for ${processedModuleId} via ${baseUrl}`);
      return { ok: true, interactive: true, jobId };
    } catch (error) {
      lastError = error;
      console.warn(`[VIDEO WORKER] interactive request failed via ${baseUrl}: ${error.message || error}`);
    }
  }

  throw new Error(
    `Interactive video generation failed for ${processedModuleId} on all base URLs: ${lastError?.message || lastError || 'Unknown error'}`
  );
}

async function callVideoGeneration(processedModuleId, companyId, userId) {
  console.log(`[VIDEO WORKER] Requesting video generation for ${processedModuleId}`);

  let lastError = null;

  for (const baseUrl of API_BASE_URLS) {
    const url = `${baseUrl}/api/gpt-video`;

    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Worker-Internal-Token': WORKER_INTERNAL_TOKEN,
          'X-User-ID': userId,
          'X-Company-ID': companyId,
        },
        body: JSON.stringify({ processed_module_id: processedModuleId }),
        timeout: 15 * 60 * 1000, // 15 minutes
      });

      const text = await response.text();
      let payload = null;
      try {
        payload = text ? JSON.parse(text) : null;
      } catch (e) {
        payload = { raw: text };
      }

      if (!response.ok) {
        const isNginxTimeout = [502, 503, 504].includes(response.status) && (!payload || payload.raw || !payload.error);
        if (isNginxTimeout) {
          //   console.log(`[VIDEO WORKER] HTTP ${response.status} from ${baseUrl}. Waiting for DB video_url update...`);
          console.log(`[VIDEO WORKER] Video generation running in background. Waiting for DB video_url update...`);
          const recoveredUrl = await waitForVideoUrlInDb(processedModuleId);
          if (recoveredUrl) {
            console.log(`[VIDEO WORKER] video found in DB for ${processedModuleId}`);
            return { ok: true, recovered: true, videoUrl: recoveredUrl };
          }
          throw new Error(`HTTP ${response.status}: DB video_url was not updated within recovery window.`);
        }

        const message = payload?.error || payload?.raw || `HTTP ${response.status}`;
        throw new Error(`HTTP ${response.status}: ${message}`);
      }

      const responseVideoUrl = payload?.videoUrl || payload?.video_url || null;
      if (hasNonEmptyString(responseVideoUrl)) {
        console.log(`[VIDEO WORKER] Video done for ${processedModuleId} via ${baseUrl}`);
        return { ok: true, videoUrl: responseVideoUrl };
      }

      const dbVideoUrl = await waitForVideoUrlInDb(processedModuleId, 120000, 5000);
      if (dbVideoUrl) {
        console.log(`[VIDEO WORKER] Video confirmed in DB for ${processedModuleId} via ${baseUrl}`);
        return { ok: true, videoUrl: dbVideoUrl };
      }

      throw new Error('API returned success but no videoUrl in response or DB.');
    } catch (error) {
      lastError = error;
      console.warn(`[VIDEO WORKER] request failed via ${baseUrl}: ${error.message || error}`);
    }
  }

  throw new Error(
    `Video generation failed for ${processedModuleId} on all base URLs: ${lastError?.message || lastError || 'Unknown error'}`
  );
}

async function processProcessedModuleRow(row) {
  const processedModuleId = row.processed_module_id;

  if (!needsVideo(row)) {
    console.log(`[VIDEO WORKER] Skipping ${processedModuleId}; video_url already present.`);
    return { ok: true, processedModuleId, skipped: true };
  }

  const { data: trainingModule, error: trainingModuleError } = await supabase
    .from('training_modules')
    .select('company_id, uploaded_by')
    .eq('module_id', row.original_module_id)
    .maybeSingle();

  if (trainingModuleError || !trainingModule?.company_id || !trainingModule?.uploaded_by) {
    throw new Error(
      `Could not resolve worker context for module ${row.original_module_id}: ${trainingModuleError?.message || 'missing company_id or uploaded_by'}`
    );
  }

  const useInteractive = await hasInteractiveVideoAddon(trainingModule.company_id);
  const useScorm = await hasScormVideoAddon(trainingModule.company_id);

  // SCORM packages are generated by the dedicated SCORM worker. Do not let
  // this legacy worker fall through to standard MP4 generation because SCORM
  // companies also receive the parent lucid_studio_video addon.
  if (useScorm) {
    return { ok: true, processedModuleId, skipped: true, reason: 'SCORM handled by dedicated worker' };
  }

  if (useInteractive) {
    const result = await callInteractiveVideoGeneration(
      processedModuleId,
      trainingModule.company_id,
      trainingModule.uploaded_by
    );
    return { ok: true, processedModuleId, ...result };
  }

  if (!needsVideo(row)) {
    console.log(`[VIDEO WORKER] Skipping ${processedModuleId}; video_url already present.`);
    return { ok: true, processedModuleId, skipped: true };
  }

  const result = await callVideoGeneration(
    processedModuleId,
    trainingModule.company_id,
    trainingModule.uploaded_by
  );
  return { ok: true, processedModuleId, ...result };
}

async function fetchRowByProcessedId(processedModuleId) {
  const { data, error } = await supabase
    .from('processed_modules')
    .select('processed_module_id, original_module_id, content, video_url, interactive_video_id')
    .eq('processed_module_id', processedModuleId)
    .maybeSingle();

  if (error) {
    throw new Error(`Processed module lookup failed: ${error.message}`);
  }

  if (!data) {
    throw new Error(`processed_module_id not found: ${processedModuleId}`);
  }

  return data;
}

async function fetchActiveModuleIds() {
  const { data, error } = await supabase
    .from('content_jobs')
    .select('module_id')
    .in('status', ACTIVE_JOB_STATUSES)
    .order('created_at', { ascending: true })
    .limit(50);

  if (error) {
    throw new Error(`Active module fetch failed: ${error.message}`);
  }

  const moduleIds = [...new Set((data || []).map((row) => row.module_id).filter(Boolean))];
  return moduleIds;
}

async function fetchNextPendingRow() {
  const activeModuleIds = await fetchActiveModuleIds();
  if (activeModuleIds.length === 0) {
    return null;
  }

  const { data, error } = await supabase
    .from('processed_modules')
    .select('processed_module_id, original_module_id, content, video_url, interactive_video_id')
    .in('original_module_id', activeModuleIds)
    .not('content', 'is', null)
    .neq('content', '')
    .or('video_url.is.null,video_url.eq.""')
    .order('created_at', { ascending: true })
    .limit(50);

  if (error) {
    throw new Error(`Pending row fetch failed: ${error.message}`);
  }

  const rows = Array.isArray(data) ? data : [];

  for (const row of rows) {
    if (!isEligible(row) || !row.original_module_id) continue;
    const supportsInteractive = await moduleSupportsAddon(row.original_module_id, 'interactive_video');
    const supportsScorm = await moduleSupportsAddon(row.original_module_id, 'lucid_studio_video_scorm');
    const supportsBasicVideo = await moduleSupportsAddon(row.original_module_id, 'lucid_studio_video');
    if (supportsScorm) continue;
    if (!supportsInteractive && !supportsBasicVideo) continue;
    if (supportsInteractive) {
      if (row.interactive_video_id) continue;
      const { data: existingCourse } = await supabase
        .from('interactive_video_courses')
        .select('id')
        .eq('processed_module_id', row.processed_module_id)
        .maybeSingle();
      if (existingCourse) continue;
    }

    // Guard for demo cap: strictly limit multimodal generation to the first 2 modules of the course
    if (await moduleSupportsAddon(row.original_module_id, 'demo_multimodal_cap_2')) {
      const { data: siblings } = await supabase
        .from('processed_modules')
        .select('processed_module_id, order_index, created_at')
        .eq('original_module_id', row.original_module_id)
        .order('order_index', { ascending: true })
        .order('created_at', { ascending: true });

      const allSiblings = siblings || [];
      const uniqueOrderIndices = Array.from(new Set(allSiblings.map((s) => s.order_index).filter((idx) => idx !== null && idx !== undefined)));
      let allowedIds;
      if (uniqueOrderIndices.length > 0) {
        const allowedIndices = new Set(uniqueOrderIndices.sort((a, b) => a - b).slice(0, 2));
        allowedIds = new Set(allSiblings.filter((s) => allowedIndices.has(s.order_index)).map((s) => s.processed_module_id));
      } else {
        allowedIds = new Set(allSiblings.slice(0, 2).map((s) => s.processed_module_id));
      }

      if (!allowedIds.has(row.processed_module_id)) {
        continue;
      }
    }

    return row;
  }

  if (rows.length > 0) {
    console.log(`[VIDEO WORKER] Pending rows fetched=${rows.length}, but none were eligible or had video addon enabled.`);
  }

  return null;
}

async function generateModuleVideo({ moduleId = null, processedModuleId = null, maxModules = null } = {}) {
  if (processedModuleId) {
    const row = await fetchRowByProcessedId(processedModuleId);
    if (!isEligible(row)) {
      return { ok: true, skipped: true, reason: 'No missing video or content too short for this processed_module_id' };
    }

    if (row.original_module_id && !(await moduleSupportsAddon(row.original_module_id, 'lucid_studio_video'))) {
      return { ok: true, skipped: true, reason: 'Video addon disabled for this module company' };
    }

    return processProcessedModuleRow(row);
  }

  if (moduleId) {
    if (!(await moduleSupportsAddon(moduleId, 'lucid_studio_video'))) {
      return { ok: true, skipped: true, reason: 'Video addon disabled for this module company' };
    }

    let effectiveMax = maxModules;
    if (effectiveMax === null && (await moduleSupportsAddon(moduleId, 'demo_multimodal_cap_2'))) {
      effectiveMax = 2;
    }

    const { data, error } = await supabase
      .from('processed_modules')
      .select('processed_module_id, original_module_id, content, video_url, order_index, created_at')
      .eq('original_module_id', moduleId)
      .order('order_index', { ascending: true })
      .order('created_at', { ascending: true });

    if (error) {
      throw new Error(`Module lookup failed: ${error.message}`);
    }

    const allRows = (data || []);
    allRows.sort((a, b) => {
      const idxA = a.order_index ?? 0;
      const idxB = b.order_index ?? 0;
      if (idxA !== idxB) return idxA - idxB;
      return new Date(a.created_at || 0) - new Date(b.created_at || 0);
    });

    let targetPool = allRows;
    if (typeof effectiveMax === 'number' && effectiveMax > 0 && targetPool.length > effectiveMax) {
      console.log(`[VIDEO WORKER] Demo cap active: restricting video generation to first ${effectiveMax} modules of course.`);
      const uniqueOrderIndices = Array.from(new Set(allRows.map((r) => r.order_index).filter((idx) => idx !== null && idx !== undefined)));
      if (uniqueOrderIndices.length > 0) {
        const allowedIndices = new Set(uniqueOrderIndices.sort((a, b) => a - b).slice(0, effectiveMax));
        targetPool = allRows.filter((r) => allowedIndices.has(r.order_index));
      } else {
        targetPool = allRows.slice(0, effectiveMax);
      }
    }

    const rows = targetPool.filter(isEligible);

    if (rows.length === 0) {
      return { ok: true, skipped: true, reason: 'No processed modules require video generation for this module_id' };
    }

    const results = [];
    for (const row of rows) {
      try {
        results.push(await processProcessedModuleRow(row));
      } catch (err) {
        console.error(`[VIDEO WORKER] Failed to process row ${row.processed_module_id}:`, err);
        results.push({ ok: false, processedModuleId: row.processed_module_id, error: err.message });
      }
    }

    return { ok: true, processedCount: rows.length, results };
  }

  throw new Error('Missing moduleId or processedModuleId');
}

async function pollLoop() {
  console.log('[VIDEO WORKER] Polling for processed_modules missing video_url with non-empty content...');
  let idleCount = 0;
  const MIN_POLL_MS = 15000;
  const MAX_POLL_MS = 120000;

  while (true) {
    try {
      const row = await fetchNextPendingRow();

      if (!row) {
        idleCount++;
      } else {
        idleCount = 0;
        await processProcessedModuleRow(row);
      }
    } catch (error) {
      console.error('[VIDEO WORKER] Poll loop error:', error.message || error);
    }

    const backoff = Math.min(MIN_POLL_MS * Math.pow(2, idleCount), MAX_POLL_MS);
    await sleep(backoff);
  }
}

module.exports = { generateModuleVideo, pollLoop };

if (require.main === module) {
  const args = process.argv.slice(2);

  if (args.includes('--poll')) {
    pollLoop().catch((error) => {
      console.error('[VIDEO WORKER] Poll loop crashed:', error);
      process.exit(1);
    });
  } else {
    const idxProcessed = args.findIndex((arg) => arg === '--processed');
    const idxModule = args.findIndex((arg) => arg === '--module');

    const processedModuleId = idxProcessed >= 0 ? args[idxProcessed + 1] : null;
    const moduleId = idxModule >= 0 ? args[idxModule + 1] : null;

    generateModuleVideo({ moduleId, processedModuleId })
      .then((result) => {
        console.log('[VIDEO WORKER] done:', result);
        process.exit(0);
      })
      .catch((error) => {
        console.error('[VIDEO WORKER] failed:', error);
        process.exit(1);
      });
  }
}
