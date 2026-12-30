"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertCircle,
  Building2,
  Check,
  ChevronDown,
  Eye,
  LayoutGrid,
  List,
  Loader2,
  PauseCircle,
  PhoneOutgoing,
  Plus,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Trash2,
  X,
} from 'lucide-react';
import {
  fetchAssignedVoiceCampaigns,
  fetchAvailableCompanies,
  fetchGlobalCampaignCatalog,
  saveCampaignCompanyAllocations,
  updateGlobalCampaignCatalogItem,
  type CampaignInputVariable,
  type CampaignInputVariableValidation,
  type CompanyOption,
  type GlobalCatalogCampaignItem,
} from '@/lib/voice/access-api';
import {
  fetchOutboundCampaignDetail,
  syncSarvamVoiceData,
} from '@/lib/voice/outbound-api';
import { useAuth } from '@/contexts/auth-context';
import type { OutboundCampaignDetail } from '@/types/outbound-campaigns';
import { OutboundCampaignDetailView } from './OutboundCampaignDetailView';

const STATUS_STYLES: Record<string, string> = {
  active: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  paused: 'bg-amber-50 text-amber-700 border-amber-200',
  scheduled: 'bg-blue-50 text-blue-700 border-blue-200',
  cancelled: 'bg-red-50 text-red-700 border-red-200',
};

export const OutboundCampaignsDashboard: React.FC = () => {
  const { isDeveloper, isSuperAdmin } = useAuth();
  const canManageGlobalCatalog = isDeveloper || isSuperAdmin;

  const [campaigns, setCampaigns] = useState<GlobalCatalogCampaignItem[]>([]);
  const [companies, setCompanies] = useState<CompanyOption[]>([]);
  const [companyFilter, setCompanyFilter] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState<string>('');

  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<'list' | 'tile'>('list');
  const didInitialSyncRef = useRef<boolean>(false);

  // Per-row Assign Companies dropdown state
  const [openDropdownId, setOpenDropdownId] = useState<string | null>(null);
  const [draftCompanyIds, setDraftCompanyIds] = useState<Set<string>>(new Set());
  const [companySearch, setCompanySearch] = useState<string>('');
  const [savingCampaignId, setSavingCampaignId] = useState<string | null>(null);

  // Detail view
  const [selectedCampaignId, setSelectedCampaignId] = useState<string | null>(null);
  const [detailData, setDetailData] = useState<OutboundCampaignDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  // Developer-only Campaign Input Variables editor
  const [varModalCampaign, setVarModalCampaign] = useState<GlobalCatalogCampaignItem | null>(null);
  const [draftVars, setDraftVars] = useState<Array<CampaignInputVariable & { optionsText: string }>>([]);
  const [expandedVarIdx, setExpandedVarIdx] = useState<number | null>(null);
  const [savingVars, setSavingVars] = useState<boolean>(false);
  const [varError, setVarError] = useState<string | null>(null);

  const openVarModal = (camp: GlobalCatalogCampaignItem) => {
    setVarError(null);
    setVarModalCampaign(camp);
    setExpandedVarIdx(null);
    setDraftVars(
      (camp.input_variables || []).map((v) => ({
        key: v.key,
        label: v.label,
        type: v.type || 'text',
        required: v.required !== false,
        options: v.options || [],
        optionsText: (v.options || []).join(', '),
        description: v.description || '',
        active: v.active !== false,
        validation: v.validation || {},
      }))
    );
  };

  const addDraftVar = () => {
    setExpandedVarIdx(draftVars.length);
    setDraftVars((prev) => [
      ...prev,
      {
        key: '',
        label: '',
        type: 'text',
        required: true,
        options: [],
        optionsText: '',
        description: '',
        active: true,
        validation: {},
      },
    ]);
  };

  const updateDraftValidation = (idx: number, patch: Partial<CampaignInputVariableValidation>) => {
    setDraftVars((prev) =>
      prev.map((it, i) =>
        i === idx ? { ...it, validation: { ...(it.validation || {}), ...patch } } : it
      )
    );
  };

  const handleSaveVars = async () => {
    if (!varModalCampaign) return;
    setVarError(null);
    const cleaned: CampaignInputVariable[] = [];
    const seenKeys = new Set<string>();
    for (let i = 0; i < draftVars.length; i += 1) {
      const v = draftVars[i];
      const key = v.key.trim();
      const label = v.label.trim();
      if (!key || !label) {
        setVarError(`Variable #${i + 1} requires both a key and a display label.`);
        return;
      }
      if (!/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(key)) {
        setVarError(`Variable key "${key}" must use letters, digits, and underscores only.`);
        return;
      }
      if (seenKeys.has(key.toLowerCase())) {
        setVarError(`Duplicate variable key "${key}".`);
        return;
      }
      seenKeys.add(key.toLowerCase());
      const options =
        v.type === 'select'
          ? v.optionsText
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean)
          : undefined;
      if (v.type === 'select' && (!options || options.length === 0)) {
        setVarError(`Select variable "${key}" must include comma-separated options.`);
        return;
      }
      const rawVal = v.validation || {};
      let validationObj: CampaignInputVariableValidation | null = null;
      if (v.type === 'text') {
        const minLen = rawVal.min_length !== undefined && rawVal.min_length !== null ? Number(rawVal.min_length) : null;
        const maxLen = rawVal.max_length !== undefined && rawVal.max_length !== null ? Number(rawVal.max_length) : null;
        const pat = rawVal.pattern?.trim() || null;
        if (minLen !== null && (!Number.isInteger(minLen) || minLen < 0)) {
          setVarError(`min_length for "${key}" must be a non-negative integer.`);
          return;
        }
        if (maxLen !== null && (!Number.isInteger(maxLen) || maxLen < 1)) {
          setVarError(`max_length for "${key}" must be a positive integer.`);
          return;
        }
        if (minLen !== null && maxLen !== null && minLen > maxLen) {
          setVarError(`min_length cannot exceed max_length for "${key}".`);
          return;
        }
        if (pat) {
          try {
            new RegExp(pat);
          } catch {
            setVarError(`Invalid regex pattern for "${key}".`);
            return;
          }
        }
        if (minLen !== null || maxLen !== null || pat !== null) {
          validationObj = { min_length: minLen, max_length: maxLen, pattern: pat };
        }
      } else if (v.type === 'number') {
        const minN = rawVal.min !== undefined && rawVal.min !== null ? Number(rawVal.min) : null;
        const maxN = rawVal.max !== undefined && rawVal.max !== null ? Number(rawVal.max) : null;
        const intOnly = Boolean(rawVal.integer_only);
        if (minN !== null && Number.isNaN(minN)) {
          setVarError(`Invalid min number for "${key}".`);
          return;
        }
        if (maxN !== null && Number.isNaN(maxN)) {
          setVarError(`Invalid max number for "${key}".`);
          return;
        }
        if (minN !== null && maxN !== null && minN > maxN) {
          setVarError(`min cannot exceed max for "${key}".`);
          return;
        }
        if (minN !== null || maxN !== null || intOnly) {
          validationObj = { min: minN, max: maxN, integer_only: intOnly };
        }
      } else if (v.type === 'date') {
        const minD = rawVal.min_date?.trim() || null;
        const maxD = rawVal.max_date?.trim() || null;
        const isDateOrToday = (s: string) => s.toLowerCase() === 'today' || /^\d{4}-\d{2}-\d{2}$/.test(s);
        if (minD && !isDateOrToday(minD)) {
          setVarError(`min_date for "${key}" must be YYYY-MM-DD or "today".`);
          return;
        }
        if (maxD && !isDateOrToday(maxD)) {
          setVarError(`max_date for "${key}" must be YYYY-MM-DD or "today".`);
          return;
        }
        validationObj = { format: 'YYYY-MM-DD', min_date: minD, max_date: maxD };
      }

      cleaned.push({
        key,
        label,
        type: v.type,
        required: v.required,
        options,
        description: v.description?.trim() || null,
        active: v.active,
        validation: validationObj,
      });
    }

    setSavingVars(true);
    try {
      const updated = await updateGlobalCampaignCatalogItem(varModalCampaign.id, {
        input_variables: cleaned,
      });
      setCampaigns((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      setNotice(`Saved ${cleaned.length} input variable(s) for "${varModalCampaign.campaign_name}".`);
      setVarModalCampaign(null);
    } catch (err) {
      setVarError(err instanceof Error ? err.message : 'Failed to save input variables.');
    } finally {
      setSavingVars(false);
    }
  };

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [catalogRes, companiesRes] = await Promise.all([
        canManageGlobalCatalog ? fetchGlobalCampaignCatalog() : fetchAssignedVoiceCampaigns(),
        canManageGlobalCatalog
          ? fetchAvailableCompanies().catch(() => [] as CompanyOption[])
          : Promise.resolve([] as CompanyOption[]),
      ]);
      setCampaigns(
        (catalogRes || []).filter(
          (c) => String(c.campaign_status || '').toLowerCase() !== 'ended'
        )
      );
      setCompanies(companiesRes);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Failed to load outbound campaigns.'
      );
    } finally {
      setLoading(false);
    }
  }, [canManageGlobalCatalog]);

  const syncAndLoad = useCallback(async () => {
    if (!canManageGlobalCatalog) {
      await loadData();
      return;
    }
    setLoading(true);
    setError(null);
    try {
      await syncSarvamVoiceData();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Failed to refresh campaigns.'
      );
    }
    await loadData();
  }, [canManageGlobalCatalog, loadData]);

  useEffect(() => {
    if (!didInitialSyncRef.current) {
      didInitialSyncRef.current = true;
      void syncAndLoad();
      return;
    }
    void loadData();
  }, [loadData, syncAndLoad]);

  const handleSelectCompany = async (camp: GlobalCatalogCampaignItem, companyId: string) => {
    setSavingCampaignId(camp.id);
    setError(null);
    setNotice(null);
    try {
      const updated = await saveCampaignCompanyAllocations(
        camp.id,
        companyId ? [companyId] : []
      );
      setCampaigns((prev) => prev.map((it) => (it.id === updated.id ? updated : it)));
      const assignedName = updated.allocated_companies[0]?.company_name;
      setNotice(
        assignedName
          ? `Assigned "${camp.campaign_name}" to ${assignedName}.`
          : `Cleared company assignment for "${camp.campaign_name}".`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update company assignment.');
    } finally {
      setSavingCampaignId(null);
    }
  };

  const openDetail = useCallback(async (sarvamCampaignId: string) => {
    setSelectedCampaignId(sarvamCampaignId);
    setDetailLoading(true);
    setDetailError(null);
    setDetailData(null);
    try {
      const detail = await fetchOutboundCampaignDetail(sarvamCampaignId);
      setDetailData(detail);
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : 'Failed to load campaign details.');
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const filteredCampaigns = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return campaigns.filter((c) => {
      const st = String(c.campaign_status || '').toLowerCase();
      if (statusFilter !== 'all' && st !== statusFilter) return false;
      if (
        companyFilter !== 'all' &&
        !c.allocated_companies.some((co) => co.company_id === companyFilter)
      ) {
        return false;
      }
      if (q) {
        const hay = `${c.campaign_name} ${c.agent_name || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [campaigns, companyFilter, searchQuery, statusFilter, isDeveloper]);

  const filteredCompanyOptions = useMemo(() => {
    const q = companySearch.trim().toLowerCase();
    if (!q) return companies;
    return companies.filter((c) => c.name.toLowerCase().includes(q));
  }, [companies, companySearch]);

  const summary = useMemo(() => {
    return {
      total: campaigns.length,
      active: campaigns.filter((c) => c.campaign_status.toLowerCase() === 'active').length,
      paused: campaigns.filter((c) => c.campaign_status.toLowerCase() === 'paused').length,
    };
  }, [campaigns]);

  if (selectedCampaignId) {
    return (
      <OutboundCampaignDetailView
        campaign={detailData}
        loading={detailLoading}
        error={detailError}
        onBack={() => {
          setSelectedCampaignId(null);
          setDetailData(null);
          setDetailError(null);
        }}
        onRetry={() => openDetail(selectedCampaignId)}
      />
    );
  }

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Outbound Campaigns</h1>
          <p className="text-sm text-slate-500 mt-1">
            Manage global outbound voice campaigns and assign them to companies.
          </p>
        </div>
        <button
          onClick={() => void syncAndLoad()}
          disabled={loading}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-gradient-to-r from-violet-600 to-purple-600 hover:from-violet-700 hover:to-purple-700 text-white text-sm font-medium shadow-sm transition-all disabled:opacity-50 self-start sm:self-auto"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {/* Feedback Banners */}
      {notice && (
        <div className="bg-emerald-50 border border-emerald-200 rounded-xl px-4 py-3 text-sm text-emerald-800 flex items-center justify-between">
          <span className="flex items-center gap-2">
            <Check className="w-4 h-4 shrink-0" />
            {notice}
          </span>
          <button
            onClick={() => setNotice(null)}
            className="text-xs font-medium text-emerald-700 hover:underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {error && (
        <div className="bg-red-50 border border-red-200 rounded-xl p-4 flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-red-600 mt-0.5 shrink-0" />
          <div className="flex-1">
            <h3 className="text-sm font-semibold text-red-900">Unable to load outbound campaigns</h3>
            <p className="text-sm text-red-700 mt-0.5">{error}</p>
          </div>
          <button
            onClick={() => void loadData()}
            className="px-3 py-1.5 rounded-lg bg-red-600 text-white text-xs font-medium hover:bg-red-700"
          >
            Retry
          </button>
        </div>
      )}

      {/* Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-gradient-to-br from-white to-violet-50/50 rounded-xl border border-violet-200/80 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-600 text-xs font-medium">
            <span>Total Outbound Campaigns</span>
            <span className="w-7 h-7 rounded-lg bg-violet-100 text-violet-600 flex items-center justify-center">
              <PhoneOutgoing className="w-4 h-4" />
            </span>
          </div>
          <p className="text-2xl font-semibold text-slate-900 mt-2">{summary.total}</p>
        </div>
        <div className="bg-gradient-to-br from-white to-emerald-50/50 rounded-xl border border-emerald-200/80 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-600 text-xs font-medium">
            <span>Active Campaigns</span>
            <span className="w-7 h-7 rounded-lg bg-emerald-100 text-emerald-600 flex items-center justify-center">
              <Activity className="w-4 h-4" />
            </span>
          </div>
          <p className="text-2xl font-semibold text-emerald-700 mt-2">{summary.active}</p>
        </div>
        <div className="bg-gradient-to-br from-white to-amber-50/50 rounded-xl border border-amber-200/80 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-600 text-xs font-medium">
            <span>Paused Campaigns</span>
            <span className="w-7 h-7 rounded-lg bg-amber-100 text-amber-600 flex items-center justify-center">
              <PauseCircle className="w-4 h-4" />
            </span>
          </div>
          <p className="text-2xl font-semibold text-amber-700 mt-2">{summary.paused}</p>
        </div>
      </div>

      {/* Filters */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 flex flex-col md:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search by campaign name or agent..."
            className="w-full pl-9 pr-3 py-2 text-sm border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
          />
        </div>
        <select
          value={companyFilter}
          onChange={(e) => setCompanyFilter(e.target.value)}
          aria-label="Filter by assigned company"
          className="px-3 py-2 text-sm border border-slate-200 rounded-lg bg-white text-slate-700"
        >
          <option value="all">All Companies</option>
          {companies.map((co) => (
            <option key={co.company_id} value={co.company_id}>
              {co.name}
            </option>
          ))}
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          aria-label="Filter by campaign status"
          className="px-3 py-2 text-sm border border-slate-200 rounded-lg bg-white text-slate-700"
        >
          <option value="all">All Statuses</option>
          <option value="active">Active</option>
          <option value="paused">Paused</option>
          <option value="scheduled">Scheduled</option>
          <option value="cancelled">Cancelled</option>
        </select>
        <div className="inline-flex items-center rounded-lg border border-violet-200/80 bg-violet-50/50 p-0.5 shrink-0">
          <button
            type="button"
            onClick={() => setViewMode('list')}
            aria-label="Row view"
            title="Row view"
            className={`inline-flex items-center justify-center p-2 rounded-md transition-all ${
              viewMode === 'list'
                ? 'bg-gradient-to-r from-violet-600 to-purple-600 text-white shadow-sm'
                : 'text-slate-600 hover:text-violet-700'
            }`}
          >
            <List className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={() => setViewMode('tile')}
            aria-label="Tile view"
            title="Tile view"
            className={`inline-flex items-center justify-center p-2 rounded-md transition-all ${
              viewMode === 'tile'
                ? 'bg-gradient-to-r from-violet-600 to-purple-600 text-white shadow-sm'
                : 'text-slate-600 hover:text-violet-700'
            }`}
          >
            <LayoutGrid className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Campaigns List or Tile Grid */}
      <div className={viewMode === 'list' ? 'bg-white rounded-xl border border-slate-200 overflow-visible' : ''}>
        {loading ? (
          <div className="bg-white rounded-xl border border-slate-200 p-12 flex flex-col items-center justify-center gap-3">
            <div className="w-7 h-7 border-2 border-blue-600 border-t-transparent rounded-full animate-spin" />
            <p className="text-sm text-slate-500">Loading outbound campaigns...</p>
          </div>
        ) : filteredCampaigns.length === 0 ? (
          <div className="bg-white rounded-xl border border-slate-200 p-12 text-center space-y-2">
            <PhoneOutgoing className="w-8 h-8 text-slate-300 mx-auto" />
            <h3 className="text-sm font-medium text-slate-900">No outbound campaigns found</h3>
            <p className="text-xs text-slate-500">
              Try clearing your filters or click Refresh to sync voice campaigns.
            </p>
          </div>
        ) : viewMode === 'tile' ? (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {filteredCampaigns.map((camp) => {
              const st = String(camp.campaign_status || 'unknown').toLowerCase();
              const statusClass =
                STATUS_STYLES[st] || 'bg-slate-100 text-slate-700 border-slate-200';
              return (
                <div
                  key={camp.id}
                  className="bg-white rounded-xl border border-violet-200/70 p-5 flex flex-col justify-between gap-4 hover:border-violet-300 hover:shadow-md transition-all"
                >
                  <div className="space-y-3">
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex items-start gap-2.5 min-w-0">
                        <span className="w-8 h-8 rounded-lg bg-gradient-to-br from-violet-600 to-purple-600 text-white flex items-center justify-center shrink-0 shadow-sm">
                          <PhoneOutgoing className="w-4 h-4" />
                        </span>
                        <div className="font-semibold text-slate-900 text-sm leading-snug pt-1">
                          {camp.campaign_name}
                        </div>
                      </div>
                      <span
                        className={`shrink-0 inline-block px-2.5 py-0.5 rounded-full text-xs font-medium capitalize border ${statusClass}`}
                      >
                        {camp.campaign_status}
                      </span>
                    </div>
                    {isDeveloper && camp.description && (
                      <p className="text-xs text-slate-500 line-clamp-2">{camp.description}</p>
                    )}
                    {canManageGlobalCatalog && (
                      <div className="pt-1">
                        <label className="block text-[11px] font-medium text-slate-500 mb-1">
                          Assigned Company
                        </label>
                        <div className="flex items-center gap-2">
                          <select
                            value={camp.allocated_companies[0]?.company_id || ''}
                            disabled={savingCampaignId === camp.id}
                            onChange={(e) => void handleSelectCompany(camp, e.target.value)}
                            aria-label={`Assign company for ${camp.campaign_name}`}
                            className="h-8 w-full rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
                          >
                            <option value="">Unassigned</option>
                            {companies.map((co) => (
                              <option key={co.company_id} value={co.company_id}>
                                {co.name}
                              </option>
                            ))}
                          </select>
                          {savingCampaignId === camp.id && (
                            <Loader2 className="w-3.5 h-3.5 animate-spin text-blue-600 shrink-0" />
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                  <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                    {isDeveloper && (
                      <button
                        type="button"
                        onClick={() => openVarModal(camp)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-blue-200 bg-blue-50/70 text-xs font-medium text-blue-700 hover:bg-blue-100 transition-colors"
                      >
                        <SlidersHorizontal className="w-3.5 h-3.5" />
                        Variables ({camp.input_variables?.length || 0})
                      </button>
                    )}
                    <button
                      onClick={() => void openDetail(camp.sarvam_campaign_id)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-violet-200 bg-violet-50/80 text-xs font-medium text-violet-700 hover:bg-violet-100 transition-colors"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      View Details
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/80 text-xs font-semibold text-slate-600">
                  <th className="py-3 px-4">Campaign Name</th>
                  <th className="py-3 px-4">Status</th>
                  {canManageGlobalCatalog && <th className="py-3 px-4">Assigned Company</th>}
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {filteredCampaigns.map((camp) => {
                  const st = String(camp.campaign_status || 'unknown').toLowerCase();
                  const statusClass =
                    STATUS_STYLES[st] || 'bg-slate-100 text-slate-700 border-slate-200';
                  const isOpen = openDropdownId === camp.id;

                  return (
                    <tr key={camp.id} className="hover:bg-violet-50/30 align-middle transition-colors">
                      <td className="py-3.5 px-4">
                        <div className="flex items-center gap-3">
                          <span className="w-8 h-8 rounded-lg bg-gradient-to-br from-violet-600 to-purple-600 text-white flex items-center justify-center shrink-0 shadow-sm">
                            <PhoneOutgoing className="w-4 h-4" />
                          </span>
                          <div>
                            <div className="font-medium text-slate-900">{camp.campaign_name}</div>
                            {isDeveloper && camp.description && (
                              <div className="text-xs text-slate-500 line-clamp-1 max-w-xs">
                                {camp.description}
                              </div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="py-3 px-4">
                        <span
                          className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-medium capitalize border ${statusClass}`}
                        >
                          {camp.campaign_status}
                        </span>
                      </td>
                      {canManageGlobalCatalog && (
                      <td className="py-3 px-4">
                        <div className="flex items-center gap-2">
                          <select
                            value={camp.allocated_companies[0]?.company_id || ''}
                            disabled={savingCampaignId === camp.id}
                            onChange={(e) => void handleSelectCompany(camp, e.target.value)}
                            aria-label={`Assign company for ${camp.campaign_name}`}
                            className="h-8 min-w-[180px] max-w-[240px] rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
                          >
                            <option value="">Unassigned</option>
                            {companies.map((co) => (
                              <option key={co.company_id} value={co.company_id}>
                                {co.name}
                              </option>
                            ))}
                          </select>
                          {savingCampaignId === camp.id && (
                            <Loader2 className="w-3.5 h-3.5 animate-spin text-blue-600 shrink-0" />
                          )}
                        </div>
                      </td>
                      )}
                      <td className="py-3.5 px-4 text-right">
                        <div className="inline-flex items-center gap-2">
                          {isDeveloper && (
                            <button
                              type="button"
                              onClick={() => openVarModal(camp)}
                              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-blue-200 bg-blue-50/70 text-xs font-medium text-blue-700 hover:bg-blue-100 transition-colors"
                            >
                              <SlidersHorizontal className="w-3.5 h-3.5" />
                              Variables ({camp.input_variables?.length || 0})
                            </button>
                          )}
                          <button
                            onClick={() => void openDetail(camp.sarvam_campaign_id)}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-violet-200 bg-violet-50/80 text-xs font-medium text-violet-700 hover:bg-violet-100 transition-colors"
                          >
                            <Eye className="w-3.5 h-3.5" />
                            View Details
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {isDeveloper && varModalCampaign && (
        <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-[1px] flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-3xl w-full max-h-[85vh] flex flex-col shadow-2xl border border-slate-200">
            <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between gap-4">
              <div>
                <h3 className="text-base font-semibold text-slate-900">
                  Campaign Input Variables — {varModalCampaign.campaign_name}
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Configure supplementary Excel fields and validation rules for this campaign.
                </p>
              </div>
              <button
                type="button"
                onClick={() => !savingVars && setVarModalCampaign(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 overflow-y-auto space-y-2.5 flex-1 bg-slate-50/40">
              {varError && (
                <div className="bg-red-50 border border-red-200 text-red-700 px-3.5 py-2.5 rounded-xl text-xs">
                  {varError}
                </div>
              )}

              {draftVars.length === 0 ? (
                <div className="text-center py-8 text-sm text-slate-500 bg-white border border-dashed border-slate-200 rounded-xl">
                  No input variables configured. Managers will use standard employee selection (no Excel required).
                </div>
              ) : (
                draftVars.map((v, idx) => {
                  const isExpanded = expandedVarIdx === idx;
                  return (
                    <div
                      key={idx}
                      className="border border-slate-200 rounded-xl bg-white shadow-xs overflow-hidden"
                    >
                      <div
                        onClick={() => setExpandedVarIdx(isExpanded ? null : idx)}
                        className="px-4 py-3 flex items-center justify-between gap-3 cursor-pointer hover:bg-slate-50/80 transition-colors"
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <span className="w-6 h-6 rounded-full bg-slate-100 text-slate-600 text-[11px] font-semibold flex items-center justify-center shrink-0">
                            {idx + 1}
                          </span>
                          <div className="min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="text-sm font-medium text-slate-900 truncate">
                                {v.label || v.key || 'New Variable'}
                              </span>
                              {v.key && (
                                <code className="text-[11px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 font-mono">
                                  {v.key}
                                </code>
                              )}
                              <span className="text-[11px] px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 font-medium">
                                {v.type}
                              </span>
                              {v.required && (
                                <span className="text-[11px] px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 font-medium">
                                  Required
                                </span>
                              )}
                              {!v.active && (
                                <span className="text-[11px] px-2 py-0.5 rounded-full bg-slate-100 text-slate-500 font-medium">
                                  Inactive
                                </span>
                              )}
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setDraftVars((prev) => prev.filter((_, i) => i !== idx));
                              if (expandedVarIdx === idx) setExpandedVarIdx(null);
                              else if (expandedVarIdx !== null && expandedVarIdx > idx) {
                                setExpandedVarIdx(expandedVarIdx - 1);
                              }
                            }}
                            className="p-1.5 rounded-lg text-slate-400 hover:text-red-600 hover:bg-red-50"
                            title="Remove variable"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                          <ChevronDown
                            className={`w-4 h-4 text-slate-400 transition-transform ${
                              isExpanded ? 'rotate-180' : ''
                            }`}
                          />
                        </div>
                      </div>

                      {isExpanded && (
                        <div className="px-4 pb-4 pt-3 border-t border-slate-100 space-y-3 bg-slate-50/40">
                          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                            <div>
                              <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                Key (app_variables)
                              </label>
                              <input
                                type="text"
                                value={v.key}
                                onChange={(e) =>
                                  setDraftVars((prev) =>
                                    prev.map((it, i) => (i === idx ? { ...it, key: e.target.value } : it))
                                  )
                                }
                                placeholder="marital_status"
                                className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white font-mono"
                              />
                            </div>
                            <div>
                              <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                Display Label
                              </label>
                              <input
                                type="text"
                                value={v.label}
                                onChange={(e) =>
                                  setDraftVars((prev) =>
                                    prev.map((it, i) => (i === idx ? { ...it, label: e.target.value } : it))
                                  )
                                }
                                placeholder="Marital Status"
                                className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white"
                              />
                            </div>
                            <div>
                              <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                Data Type
                              </label>
                              <select
                                value={v.type}
                                onChange={(e) => {
                                  const nextType = e.target.value as CampaignInputVariable['type'];
                                  setDraftVars((prev) =>
                                    prev.map((it, i) =>
                                      i === idx ? { ...it, type: nextType, validation: {} } : it
                                    )
                                  );
                                }}
                                className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white"
                              >
                                <option value="text">text</option>
                                <option value="number">number</option>
                                <option value="select">select</option>
                                <option value="boolean">boolean</option>
                                <option value="date">date</option>
                              </select>
                            </div>
                          </div>

                          {v.type === 'select' && (
                            <div>
                              <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                Allowed Options (comma-separated)
                              </label>
                              <input
                                type="text"
                                value={v.optionsText}
                                onChange={(e) =>
                                  setDraftVars((prev) =>
                                    prev.map((it, i) =>
                                      i === idx ? { ...it, optionsText: e.target.value } : it
                                    )
                                  )
                                }
                                placeholder="Single, Married, Other"
                                className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white"
                              />
                            </div>
                          )}

                          <div>
                            <label className="block text-[11px] font-medium text-slate-600 mb-1">
                              Description / Instructions
                            </label>
                            <input
                              type="text"
                              value={v.description || ''}
                              onChange={(e) =>
                                setDraftVars((prev) =>
                                  prev.map((it, i) =>
                                    i === idx ? { ...it, description: e.target.value } : it
                                  )
                                )
                              }
                              placeholder="Instructions shown in the Excel template"
                              className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white"
                            />
                          </div>

                          {/* Dynamic Validation Rules per variable type */}
                          {v.type === 'text' && (
                            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 border-t border-slate-200/70">
                              <div>
                                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                  Min Length
                                </label>
                                <input
                                  type="number"
                                  min={0}
                                  value={v.validation?.min_length ?? ''}
                                  onChange={(e) =>
                                    updateDraftValidation(idx, {
                                      min_length: e.target.value === '' ? null : Number(e.target.value),
                                    })
                                  }
                                  placeholder="e.g. 2"
                                  className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white"
                                />
                              </div>
                              <div>
                                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                  Max Length
                                </label>
                                <input
                                  type="number"
                                  min={1}
                                  value={v.validation?.max_length ?? ''}
                                  onChange={(e) =>
                                    updateDraftValidation(idx, {
                                      max_length: e.target.value === '' ? null : Number(e.target.value),
                                    })
                                  }
                                  placeholder="e.g. 100"
                                  className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white"
                                />
                              </div>
                              <div>
                                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                  Regex Pattern
                                </label>
                                <input
                                  type="text"
                                  value={v.validation?.pattern ?? ''}
                                  onChange={(e) =>
                                    updateDraftValidation(idx, {
                                      pattern: e.target.value === '' ? null : e.target.value,
                                    })
                                  }
                                  placeholder="e.g. ^[A-Za-z ]+$"
                                  className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white font-mono"
                                />
                              </div>
                            </div>
                          )}

                          {v.type === 'number' && (
                            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 border-t border-slate-200/70 items-end">
                              <div>
                                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                  Min Value
                                </label>
                                <input
                                  type="number"
                                  value={v.validation?.min ?? ''}
                                  onChange={(e) =>
                                    updateDraftValidation(idx, {
                                      min: e.target.value === '' ? null : Number(e.target.value),
                                    })
                                  }
                                  placeholder="e.g. 1"
                                  className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white"
                                />
                              </div>
                              <div>
                                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                  Max Value
                                </label>
                                <input
                                  type="number"
                                  value={v.validation?.max ?? ''}
                                  onChange={(e) =>
                                    updateDraftValidation(idx, {
                                      max: e.target.value === '' ? null : Number(e.target.value),
                                    })
                                  }
                                  placeholder="e.g. 20"
                                  className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white"
                                />
                              </div>
                              <label className="inline-flex items-center gap-2 h-9 text-xs text-slate-700 cursor-pointer">
                                <input
                                  type="checkbox"
                                  checked={Boolean(v.validation?.integer_only)}
                                  onChange={(e) =>
                                    updateDraftValidation(idx, { integer_only: e.target.checked })
                                  }
                                />
                                Integer only
                              </label>
                            </div>
                          )}

                          {v.type === 'date' && (
                            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 border-t border-slate-200/70">
                              <div>
                                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                  Date Format
                                </label>
                                <input
                                  type="text"
                                  value="YYYY-MM-DD"
                                  readOnly
                                  className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-slate-100 text-slate-500 font-mono"
                                />
                              </div>
                              <div>
                                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                  Min Date (or &quot;today&quot;)
                                </label>
                                <input
                                  type="text"
                                  value={v.validation?.min_date ?? ''}
                                  onChange={(e) =>
                                    updateDraftValidation(idx, {
                                      min_date: e.target.value === '' ? null : e.target.value,
                                    })
                                  }
                                  placeholder="today or YYYY-MM-DD"
                                  className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white font-mono"
                                />
                              </div>
                              <div>
                                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                                  Max Date (or &quot;today&quot;)
                                </label>
                                <input
                                  type="text"
                                  value={v.validation?.max_date ?? ''}
                                  onChange={(e) =>
                                    updateDraftValidation(idx, {
                                      max_date: e.target.value === '' ? null : e.target.value,
                                    })
                                  }
                                  placeholder="YYYY-MM-DD or empty"
                                  className="w-full h-9 px-2.5 text-xs border border-slate-200 rounded-lg bg-white font-mono"
                                />
                              </div>
                            </div>
                          )}

                          {v.type === 'boolean' && (
                            <div className="pt-2 border-t border-slate-200/70 text-[11px] text-slate-500">
                              Accepts true/false, yes/no, or 1/0 and normalizes to boolean.
                            </div>
                          )}

                          <div className="flex items-center gap-5 pt-2 border-t border-slate-200/70 text-xs text-slate-700">
                            <label className="inline-flex items-center gap-1.5 cursor-pointer">
                              <input
                                type="checkbox"
                                checked={v.required}
                                onChange={(e) =>
                                  setDraftVars((prev) =>
                                    prev.map((it, i) =>
                                      i === idx ? { ...it, required: e.target.checked } : it
                                    )
                                  )
                                }
                              />
                              Required
                            </label>
                            <label className="inline-flex items-center gap-1.5 cursor-pointer">
                              <input
                                type="checkbox"
                                checked={v.active}
                                onChange={(e) =>
                                  setDraftVars((prev) =>
                                    prev.map((it, i) =>
                                      i === idx ? { ...it, active: e.target.checked } : it
                                    )
                                  )
                                }
                              />
                              Active
                            </label>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>

            <div className="px-6 py-3.5 border-t border-slate-200 flex items-center justify-between gap-2 bg-white rounded-b-2xl">
              <button
                type="button"
                onClick={addDraftVar}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Plus className="w-3.5 h-3.5" /> Add Input Variable
              </button>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={savingVars}
                  onClick={() => setVarModalCampaign(null)}
                  className="px-3 py-1.5 text-xs font-medium text-slate-600 hover:text-slate-900"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={savingVars}
                  onClick={() => void handleSaveVars()}
                  className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 disabled:opacity-50"
                >
                  {savingVars && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  Save Variables
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
