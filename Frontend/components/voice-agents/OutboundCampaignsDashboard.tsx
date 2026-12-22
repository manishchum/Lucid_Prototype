"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertCircle,
  Building2,
  Check,
  ChevronDown,
  Eye,
  Loader2,
  PauseCircle,
  PhoneOutgoing,
  RefreshCw,
  Search,
} from 'lucide-react';
import {
  fetchAssignedVoiceCampaigns,
  fetchAvailableCompanies,
  fetchGlobalCampaignCatalog,
  saveCampaignCompanyAllocations,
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

  const openAssignDropdown = (camp: GlobalCatalogCampaignItem) => {
    if (openDropdownId === camp.id) {
      setOpenDropdownId(null);
      return;
    }
    setOpenDropdownId(camp.id);
    setCompanySearch('');
    setDraftCompanyIds(new Set(camp.allocated_companies.map((c) => c.company_id)));
  };

  const toggleCompany = (companyId: string) => {
    setDraftCompanyIds((prev) => {
      const next = new Set(prev);
      if (next.has(companyId)) next.delete(companyId);
      else next.add(companyId);
      return next;
    });
  };

  const handleSaveCompanies = async (camp: GlobalCatalogCampaignItem) => {
    setSavingCampaignId(camp.id);
    setError(null);
    setNotice(null);
    try {
      const updated = await saveCampaignCompanyAllocations(
        camp.id,
        Array.from(draftCompanyIds)
      );
      setCampaigns((prev) => prev.map((it) => (it.id === updated.id ? updated : it)));
      setNotice(
        `Updated company assignments for "${camp.campaign_name}" (${updated.allocated_company_count} assigned).`
      );
      setOpenDropdownId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update company assignments.');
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
        const hay = `${c.campaign_name} ${c.sarvam_campaign_id} ${c.agent_name || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [campaigns, companyFilter, searchQuery, statusFilter]);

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
            Manage global Sarvam outbound campaigns and assign them to companies.
          </p>
        </div>
        <button
          onClick={() => void syncAndLoad()}
          disabled={loading}
          className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700 disabled:opacity-50 self-start sm:self-auto"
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
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>Total Outbound Campaigns</span>
            <PhoneOutgoing className="w-4 h-4 text-blue-600" />
          </div>
          <p className="text-2xl font-semibold text-slate-900 mt-2">{summary.total}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>Active Campaigns</span>
            <Activity className="w-4 h-4 text-emerald-600" />
          </div>
          <p className="text-2xl font-semibold text-slate-900 mt-2">{summary.active}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>Paused Campaigns</span>
            <PauseCircle className="w-4 h-4 text-amber-600" />
          </div>
          <p className="text-2xl font-semibold text-slate-900 mt-2">{summary.paused}</p>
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
            placeholder="Search by campaign name, Sarvam ID, or agent..."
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
      </div>

      {/* Campaigns Table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-visible">
        {loading ? (
          <div className="p-12 flex flex-col items-center justify-center gap-3">
            <div className="w-7 h-7 border-2 border-blue-600 border-t-transparent rounded-full animate-spin" />
            <p className="text-sm text-slate-500">Loading outbound campaigns...</p>
          </div>
        ) : filteredCampaigns.length === 0 ? (
          <div className="p-12 text-center space-y-2">
            <PhoneOutgoing className="w-8 h-8 text-slate-300 mx-auto" />
            <h3 className="text-sm font-medium text-slate-900">No outbound campaigns found</h3>
            <p className="text-xs text-slate-500">
              Try clearing your filters or click Refresh to sync from Sarvam.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/80 text-xs font-semibold text-slate-600">
                  <th className="py-3 px-4">Campaign Name</th>
                  <th className="py-3 px-4">Sarvam Mapping</th>
                  <th className="py-3 px-4">Status</th>
                  {canManageGlobalCatalog && <th className="py-3 px-4">Assigned Companies</th>}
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
                    <tr key={camp.id} className="hover:bg-slate-50/60 align-top">
                      <td className="py-3 px-4">
                        <div className="font-medium text-slate-900">{camp.campaign_name}</div>
                        {camp.description && (
                          <div className="text-xs text-slate-500 line-clamp-1 max-w-xs">
                            {camp.description}
                          </div>
                        )}
                      </td>
                      <td className="py-3 px-4 font-mono text-xs text-slate-600">
                        <div>{camp.sarvam_campaign_id}</div>
                        {camp.agent_name && (
                          <div className="text-slate-400 font-sans mt-0.5">{camp.agent_name}</div>
                        )}
                      </td>
                      <td className="py-3 px-4">
                        <span
                          className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-medium capitalize border ${statusClass}`}
                        >
                          {camp.campaign_status}
                        </span>
                      </td>
                      {canManageGlobalCatalog && (
                      <td className="py-3 px-4 relative">
                        <div className="flex flex-wrap items-center gap-1.5 mb-1.5">
                          {camp.allocated_companies.length === 0 ? (
                            <span className="text-xs text-slate-400">None assigned</span>
                          ) : (
                            camp.allocated_companies.map((c) => (
                              <span
                                key={c.company_id}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs bg-blue-50 text-blue-700 border border-blue-100"
                              >
                                <Building2 className="w-3 h-3" />
                                {c.company_name}
                              </span>
                            ))
                          )}
                        </div>

                        <button
                          type="button"
                          onClick={() => openAssignDropdown(camp)}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-slate-200 bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
                        >
                          Assign Companies ({camp.allocated_company_count})
                          <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
                        </button>

                        {isOpen && (
                          <div className="mt-2 w-72 bg-white rounded-xl border border-slate-200 shadow-lg p-3 space-y-2.5 z-30 relative">
                            <div className="relative">
                              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                              <input
                                type="text"
                                value={companySearch}
                                onChange={(e) => setCompanySearch(e.target.value)}
                                placeholder="Search companies..."
                                className="w-full pl-8 pr-2.5 py-1.5 text-xs border border-slate-200 rounded-lg"
                              />
                            </div>
                            <div className="max-h-44 overflow-y-auto divide-y divide-slate-100">
                              {filteredCompanyOptions.length === 0 ? (
                                <div className="py-3 text-center text-xs text-slate-400">
                                  No companies found
                                </div>
                              ) : (
                                filteredCompanyOptions.map((co) => (
                                  <label
                                    key={co.company_id}
                                    className="flex items-center gap-2 py-1.5 px-1 text-xs text-slate-700 hover:bg-slate-50 cursor-pointer"
                                  >
                                    <input
                                      type="checkbox"
                                      checked={draftCompanyIds.has(co.company_id)}
                                      onChange={() => toggleCompany(co.company_id)}
                                      className="rounded border-slate-300 text-blue-600"
                                    />
                                    <span className="truncate">{co.name}</span>
                                  </label>
                                ))
                              )}
                            </div>
                            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
                              <button
                                type="button"
                                onClick={() => setOpenDropdownId(null)}
                                className="px-2.5 py-1 text-xs text-slate-600 hover:text-slate-900"
                              >
                                Cancel
                              </button>
                              <button
                                type="button"
                                disabled={savingCampaignId === camp.id}
                                onClick={() => void handleSaveCompanies(camp)}
                                className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 disabled:opacity-50"
                              >
                                {savingCampaignId === camp.id && (
                                  <Loader2 className="w-3 h-3 animate-spin" />
                                )}
                                Save
                              </button>
                            </div>
                          </div>
                        )}
                      </td>
                      )}
                      <td className="py-3 px-4 text-right">
                        <button
                          onClick={() => void openDetail(camp.sarvam_campaign_id)}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs font-medium text-slate-700 hover:bg-slate-100"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          View Details
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
