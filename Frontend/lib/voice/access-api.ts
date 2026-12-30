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

export interface CampaignInputVariableValidation {
  min_length?: number | null;
  max_length?: number | null;
  pattern?: string | null;
  min?: number | null;
  max?: number | null;
  integer_only?: boolean | null;
  format?: 'YYYY-MM-DD' | null;
  min_date?: string | null;
  max_date?: string | null;
}

export interface CampaignInputVariable {
  key: string;
  label: string;
  type: 'text' | 'number' | 'select' | 'boolean' | 'date';
  required: boolean;
  options?: string[] | null;
  description?: string | null;
  active: boolean;
  validation?: CampaignInputVariableValidation | null;
}

export interface GlobalCatalogCampaignItem {
  id: string;
  sarvam_campaign_id: string;
  campaign_name: string;
  description: string | null;
  campaign_status: string;
  sarvam_agent_id: string | null;
  sarvam_app_version: number | null;
  agent_name: string | null;
  is_global: boolean;
  catalog_status: 'active' | 'archived' | 'draft';
  is_active: boolean;
  allocated_company_count: number;
  allocated_companies: Array<{ company_id: string; company_name: string }>;
  input_variables?: CampaignInputVariable[];
}

export interface CompanyAllocationItem {
  id: string;
  sarvam_campaign_id: string;
  campaign_name: string;
  description: string | null;
  campaign_status: string;
  agent_name: string | null;
  is_global: boolean;
  catalog_status: string;
  allocated: boolean;
}

export interface CompanyEmployeeAccessSummary {
  user_id: string;
  name: string;
  email: string | null;
  role: string;
  is_active: boolean;
  assigned_campaign_count: number;
  assigned_campaign_ids: string[];
}

export interface EmployeeCampaignAccessItem {
  id: string;
  sarvam_campaign_id: string;
  campaign_name: string;
  description: string | null;
  campaign_status: string;
  agent_name: string | null;
  assigned: boolean;
}

export interface CompanyOption {
  company_id: string;
  name: string;
}

export async function fetchAvailableCompanies(): Promise<CompanyOption[]> {
  const res = await fetchWithAuth(`${API_BASE}/api/companies/`);
  const json = await parseJsonOrThrow<{
    success?: boolean;
    data?: {
      companies?: Array<{
        company_id: string;
        name?: string;
        subscription_addons?: string[] | null;
      }>;
    };
  }>(res);
  const raw = json?.data?.companies || [];
  return raw
    .filter((c) => {
      const addons = Array.isArray(c.subscription_addons) ? c.subscription_addons : [];
      return addons.some((a) => String(a).trim().toLowerCase() === 'voice_agent');
    })
    .map((c) => ({
      company_id: String(c.company_id),
      name: String(c.name || c.company_id),
    }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

export async function saveCampaignCompanyAllocations(
  campaignId: string,
  companyIds: string[]
): Promise<GlobalCatalogCampaignItem> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/access/global/campaigns/${encodeURIComponent(campaignId)}/companies`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ company_ids: companyIds }),
    }
  );
  return parseJsonOrThrow<GlobalCatalogCampaignItem>(res);
}

export async function fetchAssignedVoiceCampaigns(
  companyId?: string
): Promise<GlobalCatalogCampaignItem[]> {
  const qs = companyId ? `?company_id=${encodeURIComponent(companyId)}` : '';
  const res = await fetchWithAuth(`${API_BASE}/api/voice/access/assigned-campaigns${qs}`);
  return parseJsonOrThrow<GlobalCatalogCampaignItem[]>(res);
}

export async function fetchGlobalCampaignCatalog(): Promise<GlobalCatalogCampaignItem[]> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/access/global/campaigns`);
  return parseJsonOrThrow<GlobalCatalogCampaignItem[]>(res);
}

export async function updateGlobalCampaignCatalogItem(
  campaignId: string,
  payload: {
    is_global?: boolean;
    catalog_status?: 'active' | 'archived' | 'draft';
    input_variables?: CampaignInputVariable[];
  }
): Promise<GlobalCatalogCampaignItem> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/access/global/campaigns/${encodeURIComponent(campaignId)}`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );
  return parseJsonOrThrow<GlobalCatalogCampaignItem>(res);
}

export async function fetchCompanyCampaignAllocations(
  companyId: string
): Promise<CompanyAllocationItem[]> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/access/companies/${encodeURIComponent(companyId)}/campaigns`
  );
  return parseJsonOrThrow<CompanyAllocationItem[]>(res);
}

export async function saveCompanyCampaignAllocations(
  companyId: string,
  campaignIds: string[]
): Promise<{ company_id: string; allocated_count: number; campaign_ids: string[] }> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/access/companies/${encodeURIComponent(companyId)}/campaigns`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ campaign_ids: campaignIds }),
    }
  );
  return parseJsonOrThrow(res);
}

export async function fetchCompanyEmployeesAccess(
  companyId: string
): Promise<CompanyEmployeeAccessSummary[]> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/access/companies/${encodeURIComponent(companyId)}/employees`
  );
  return parseJsonOrThrow<CompanyEmployeeAccessSummary[]>(res);
}

export async function fetchEmployeeCampaignPermissions(
  companyId: string,
  userId: string
): Promise<EmployeeCampaignAccessItem[]> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/access/companies/${encodeURIComponent(companyId)}/employees/${encodeURIComponent(userId)}/campaigns`
  );
  return parseJsonOrThrow<EmployeeCampaignAccessItem[]>(res);
}

export async function saveEmployeeCampaignPermissions(
  companyId: string,
  userId: string,
  campaignIds: string[]
): Promise<{ company_id: string; user_id: string; assigned_count: number; campaign_ids: string[] }> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/access/companies/${encodeURIComponent(companyId)}/employees/${encodeURIComponent(userId)}/campaigns`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ campaign_ids: campaignIds }),
    }
  );
  return parseJsonOrThrow(res);
}
