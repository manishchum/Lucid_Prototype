import { fetchWithAuth } from '@/lib/fetch-with-auth';

const API_BASE = (process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');

async function parseJsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) {
        message = typeof errBody.detail === 'string' ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      const text = await res.text().catch(() => '');
      if (text) message = text;
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export interface CampaignVariableDefinition {
  key: string;
  label: string;
  type: 'text' | 'number' | 'select' | 'boolean' | 'date';
  required: boolean;
  options?: string[];
  description?: string | null;
  active?: boolean;
}

export interface SurveyCampaignItem {
  id: string;
  sarvam_campaign_id: string | null;
  campaign_name: string;
  description: string | null;
  campaign_status: string;
  eligible_for_cohort_streaming: boolean;
  agent_name: string | null;
  sarvam_agent_id: string | null;
  configured_input_variables: string[];
  variable_definitions?: CampaignVariableDefinition[];
  requires_excel?: boolean;
}

export interface ExcelInvalidRow {
  row_number?: number;
  employee_id: string | null;
  name?: string;
  reason: string;
  stage?: string;
}

export interface ExcelValidPreviewRecord {
  row_number: number;
  employee_id: string;
  name: string;
  masked_phone: string;
  department_name: string | null;
  excel_variables: Record<string, string | number | boolean>;
}

export interface ExcelValidatedRow {
  row_number: number;
  employee_id: string | null;
  user_name?: string | null;
  phone_number?: string | null;
  name: string | null;
  masked_phone: string | null;
  phone_valid: boolean;
  phone_error: string | null;
  department_name: string | null;
  excel_variables: Record<string, string | number | boolean>;
  status: 'valid' | 'invalid';
  reason: string | null;
  stage: string | null;
  field_errors?: Record<string, string>;
}

export interface ExcelValidationPreviewResponse {
  preview: true;
  batch_id?: string;
  campaign_id: string;
  campaign_name: string | null;
  original_filename: string;
  total_rows: number;
  valid_rows: number;
  invalid_rows_count: number;
  rows: ExcelValidatedRow[];
  valid_records: ExcelValidPreviewRecord[];
  invalid_rows: ExcelInvalidRow[];
  can_submit: boolean;
}

export interface SurveyEmployeeItem {
  user_id: string;
  name: string;
  email: string | null;
  phone: string | null;
  normalized_phone: string | null;
  masked_phone: string;
  phone_valid: boolean;
  phone_error: string | null;
  contactable: boolean;
  department_id: string | null;
  department_name: string | null;
  sub_department_id: string | null;
  sub_department_name: string | null;
  manager_id: string | null;
  manager_name: string | null;
  latest_call_status: string | null;
}

export interface SurveyDepartmentOption {
  department_id: string;
  department_name: string;
}

export interface SurveyExecuteResponse {
  batch_id: string;
  batch_name: string;
  campaign_id: string;
  sarvam_campaign_id: string;
  campaign_name: string;
  total_recipients: number;
  accepted_recipients: number;
  rejected_recipients: number;
  invalid_rows: Array<{ employee_id: string; name?: string; reason: string }>;
  cohort_ids: string[];
  status: string;
  call_execution_status: string;
}

export interface SurveyExecutionItem {
  id: string;
  company_id: string;
  outbound_campaign_id: string | null;
  sarvam_campaign_id: string | null;
  campaign_name?: string | null;
  batch_id: string | null;
  employee_user_id: string | null;
  department_id: string | null;
  department_name_snapshot: string | null;
  recipient_name: string | null;
  recipient_phone: string;
  user_identifier: string;
  cohort_id: string | null;
  attempt_id: string | null;
  interaction_id: string | null;
  retry_attempt: number;
  connectivity_status: string | null;
  completion_status: string;
  failure_reason: string | null;
  duration_seconds: number | null;
  executed_at: string | null;
  end_datetime: string | null;
  output_agent_variables: Record<string, unknown> | null;
  has_recording?: boolean;
  created_at: string;
}

export interface SurveyExecutionDetail extends SurveyExecutionItem {
  interaction_transcript: Array<{ role: string; en_text: string; indic_text?: string | null }> | null;
  initial_agent_variables: Record<string, unknown> | null;
  final_agent_variables: Record<string, unknown> | null;
  attempts: Array<{
    id: string;
    retry_attempt: number;
    attempt_id: string | null;
    interaction_id: string | null;
    connectivity_status: string | null;
    completion_status: string;
    duration_seconds: number | null;
    executed_at: string | null;
    failure_reason: string | null;
  }>;
  signed_recording_url: string | null;
}

export async function fetchSurveyCampaigns(companyId?: string): Promise<{
  company_id: string;
  items: SurveyCampaignItem[];
  total: number;
}> {
  const qs = companyId ? `?company_id=${encodeURIComponent(companyId)}` : '';
  const res = await fetchWithAuth(`${API_BASE}/api/voice-surveys/campaigns${qs}`);
  return parseJsonOrThrow(res);
}

export async function fetchSurveyCompanyEmployees(
  companyId: string,
  params?: { departmentId?: string; search?: string }
): Promise<{
  company_id: string;
  items: SurveyEmployeeItem[];
  total: number;
  departments: SurveyDepartmentOption[];
}> {
  const qs = new URLSearchParams();
  if (params?.departmentId && params.departmentId !== 'all') {
    qs.set('department_id', params.departmentId);
  }
  if (params?.search && params.search.trim()) {
    qs.set('search', params.search.trim());
  }
  const qStr = qs.toString();
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice-surveys/companies/${encodeURIComponent(companyId)}/employees${qStr ? `?${qStr}` : ''}`
  );
  return parseJsonOrThrow(res);
}

export async function executeVoiceSurvey(payload: {
  company_id: string;
  campaign_id: string;
  employee_ids: string[];
  department_id?: string | null;
  batch_name?: string;
  client_request_id: string;
}): Promise<SurveyExecuteResponse> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice-surveys/execute`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow(res);
}

export async function downloadVoiceSurveyTemplate(
  campaignId: string,
  companyId?: string
): Promise<{ blob: Blob; filename: string }> {
  const qs = companyId ? `?company_id=${encodeURIComponent(companyId)}` : '';
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice-surveys/campaigns/${encodeURIComponent(campaignId)}/template${qs}`
  );
  if (!res.ok) {
    await parseJsonOrThrow(res);
  }
  const disposition = res.headers.get('content-disposition') || '';
  const match = disposition.match(/filename="?([^"]+)"?/i);
  const filename = match?.[1] || 'campaign_template.xlsx';
  const blob = await res.blob();
  return { blob, filename };
}

export async function executeVoiceSurveyExcel(payload: {
  company_id: string;
  campaign_id: string;
  file: File;
  batch_name?: string;
  confirm: boolean;
  client_request_id?: string;
}): Promise<ExcelValidationPreviewResponse | SurveyExecuteResponse> {
  const form = new FormData();
  form.append('company_id', payload.company_id);
  form.append('campaign_id', payload.campaign_id);
  form.append('confirm', String(payload.confirm));
  if (payload.batch_name) form.append('batch_name', payload.batch_name);
  if (payload.client_request_id) form.append('client_request_id', payload.client_request_id);
  form.append('file', payload.file);

  const res = await fetchWithAuth(`${API_BASE}/api/voice-surveys/execute-excel`, {
    method: 'POST',
    body: form,
  });
  return parseJsonOrThrow(res);
}

export async function revalidateVoiceSurveyExcelRow(payload: {
  company_id: string;
  campaign_id: string;
  batch_id?: string;
  row_number: number;
  employee_id: string | null;
  user_name?: string | null;
  phone_number?: string | null;
  excel_variables: Record<string, string | number | boolean>;
  existing_valid_employee_ids: string[];
  existing_valid_phones?: string[];
}): Promise<ExcelValidatedRow> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice-surveys/execute-excel/revalidate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow<ExcelValidatedRow>(res);
}

export async function submitVoiceSurveyExcelRows(payload: {
  company_id: string;
  campaign_id: string;
  batch_id?: string;
  original_filename: string;
  batch_name?: string;
  client_request_id: string;
  rows: Array<{
    row_number: number;
    employee_id: string | null;
    user_name?: string | null;
    phone_number?: string | null;
    excel_variables: Record<string, string | number | boolean>;
  }>;
}): Promise<SurveyExecuteResponse> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice-surveys/execute-excel/submit`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow<SurveyExecuteResponse>(res);
}

export async function fetchSurveyExecutions(params?: {
  company_id?: string;
  department_id?: string;
  campaign_id?: string;
  batch_id?: string;
  status?: string;
  limit?: number;
}): Promise<{ items: SurveyExecutionItem[]; total: number }> {
  const qs = new URLSearchParams();
  if (params?.company_id && params.company_id !== 'all') qs.set('company_id', params.company_id);
  if (params?.department_id && params.department_id !== 'all') qs.set('department_id', params.department_id);
  if (params?.campaign_id && params.campaign_id !== 'all') qs.set('campaign_id', params.campaign_id);
  if (params?.batch_id) qs.set('batch_id', params.batch_id);
  if (params?.status && params.status !== 'all') qs.set('status', params.status);
  if (params?.limit) qs.set('limit', String(params.limit));
  const qStr = qs.toString();
  const res = await fetchWithAuth(`${API_BASE}/api/voice-surveys/executions${qStr ? `?${qStr}` : ''}`);
  return parseJsonOrThrow(res);
}

export async function fetchSurveyExecutionDetail(executionId: string): Promise<SurveyExecutionDetail> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice-surveys/executions/${encodeURIComponent(executionId)}`
  );
  return parseJsonOrThrow(res);
}
