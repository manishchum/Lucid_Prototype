'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Calendar, Play, RefreshCw } from 'lucide-react';
import { formatDateTime } from './eval-ui-helpers';
import { useAuth } from '@/contexts/auth-context';
import { useTenant } from '@/contexts/tenant-context';
import { fetchAssignedVoiceCampaigns, fetchGlobalCampaignCatalog } from '@/lib/voice/access-api';
import { fetchOutboundAgents, fetchOutboundCampaigns } from '@/lib/voice/outbound-api';
import {
  fetchCalibrationReport,
  fetchEvaluationProfiles,
  fetchEvaluationResults,
  fetchEvaluationSummary,
  fetchInteractionEvaluationDetail,
  triggerEvaluationRun,
  type CalibrationRecord,
  type CalibrationReport,
  type EvaluationProfileConfig,
  type EvaluationSummaryResponse,
  type InteractionEvaluationDetailResponse,
  type InteractionEvaluationResult,
} from '@/lib/voice/evaluations-api';
import { CalibrationTab } from './CalibrationTab';
import { CallEvaluationsTab } from './CallEvaluationsTab';
import { EvaluationProfilesTab } from './EvaluationProfilesTab';
import { OverviewTab } from './OverviewTab';
import { RootCausesTab } from './RootCausesTab';
import { RunEvaluationModal } from './RunEvaluationModal';
import { SimulatorRegressionTab } from './SimulatorRegressionTab';

type MainTab = 'overview' | 'call_evaluations' | 'root_causes' | 'calibration' | 'simulator' | 'profiles';

export default function VoiceEvaluationApp() {
  const { isDeveloper } = useAuth();
  const { activeCompanyId } = useTenant();
  const hasAccess = isDeveloper;

  const [activeTab, setActiveTab] = useState<MainTab>('overview');
  const [dateFrom, setDateFrom] = useState<string>('');
  const [dateTo, setDateTo] = useState<string>('');

  // Filter & pagination state
  const [agentFilter, setAgentFilter] = useState<string>('all');
  const [campaignFilter, setCampaignFilter] = useState<string>('all');
  const [decisionFilter, setDecisionFilter] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [sortBy, setSortBy] = useState<string>('evaluated_at');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [page, setPage] = useState<number>(1);
  const pageSize = 20;

  // Data state
  const [results, setResults] = useState<InteractionEvaluationResult[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [totalPages, setTotalPages] = useState<number>(1);
  const [resultsLoading, setResultsLoading] = useState<boolean>(false);
  const [resultsError, setResultsError] = useState<string | null>(null);

  const [summary, setSummary] = useState<EvaluationSummaryResponse | null>(null);
  const [globalSummary, setGlobalSummary] = useState<EvaluationSummaryResponse | null>(null);
  const [summaryLoading, setSummaryLoading] = useState<boolean>(false);
  const [summaryError, setSummaryError] = useState<string | null>(null);

  const [calReport, setCalReport] = useState<CalibrationReport | null>(null);
  const [calRecords, setCalRecords] = useState<CalibrationRecord[]>([]);
  const [calLoading, setCalLoading] = useState<boolean>(false);
  const [calError, setCalError] = useState<string | null>(null);
  const [reviewTarget, setReviewTarget] = useState<InteractionEvaluationResult | null>(null);

  const reviewedInteractionIds = useMemo(
    () => new Set(calRecords.map((c) => c.interaction_id)),
    [calRecords]
  );

  const [defaultProfile, setDefaultProfile] = useState<EvaluationProfileConfig | null>(null);
  const [profiles, setProfiles] = useState<EvaluationProfileConfig[]>([]);
  const [profilesLoading, setProfilesLoading] = useState<boolean>(false);

  const [agents, setAgents] = useState<Array<{ id: string; name: string }>>([]);
  const [campaigns, setCampaigns] = useState<Array<{ id: string; name: string; agentId?: string; status?: string }>>([]);

  // Selection & detail panel state
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [activeInteractionId, setActiveInteractionId] = useState<string | null>(null);
  const [detail, setDetail] = useState<InteractionEvaluationDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [reEvaluating, setReEvaluating] = useState<boolean>(false);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  const [runModalOpen, setRunModalOpen] = useState<boolean>(false);

  const loadAgentsAndCampaigns = useCallback(async () => {
    try {
      const [agRes, catalogList, campRes] = await Promise.all([
        fetchOutboundAgents().catch(() => null),
        fetchGlobalCampaignCatalog().catch(() => null),
        fetchOutboundCampaigns({ limit: 100 }).catch(() => null),
      ]);
      if (agRes?.items) {
        setAgents(
          agRes.items.map((a) => ({
            id: a.external_agent_id || a.id,
            name: a.external_agent_name || a.external_agent_id || a.id,
          }))
        );
      }
      if (Array.isArray(catalogList) && catalogList.length > 0) {
        setCampaigns(
          catalogList.map((c) => ({
            id: c.sarvam_campaign_id || c.id,
            name: c.campaign_name || c.sarvam_campaign_id || c.id,
            agentId: c.sarvam_agent_id || undefined,
            status: c.campaign_status || undefined,
          }))
        );
      } else if (campRes?.items) {
        setCampaigns(
          campRes.items.map((c) => ({
            id: c.campaign_id || c.id || '',
            name: c.name || c.campaign_id || c.id || '',
            agentId: c.app_id || undefined,
            status: c.status || undefined,
          }))
        );
      }
    } catch {
      // Non-fatal metadata load
    }
  }, []);

  const loadResults = useCallback(async () => {
    setResultsLoading(true);
    setResultsError(null);
    try {
      const res = await fetchEvaluationResults({
        agent_id: agentFilter,
        campaign_id: campaignFilter,
        decision: decisionFilter,
        date_from: dateFrom ? new Date(dateFrom).toISOString() : undefined,
        date_to: dateTo ? new Date(`${dateTo}T23:59:59`).toISOString() : undefined,
        search: searchQuery,
        sort_by: sortBy,
        sort_dir: sortDir,
        page,
        page_size: pageSize,
      });
      setResults(res.items || []);
      setTotal(res.total || 0);
      setTotalPages(res.total_pages || 1);
    } catch (err) {
      setResultsError(err instanceof Error ? err.message : 'Failed to load evaluation results.');
    } finally {
      setResultsLoading(false);
    }
  }, [activeCompanyId, agentFilter, campaignFilter, decisionFilter, dateFrom, dateTo, searchQuery, sortBy, sortDir, page]);

  const loadSummary = useCallback(async () => {
    setSummaryLoading(true);
    setSummaryError(null);
    const fromIso = dateFrom ? new Date(dateFrom).toISOString() : undefined;
    const toIso = dateTo ? new Date(`${dateTo}T23:59:59`).toISOString() : undefined;
    try {
      const [filteredRes, allRes] = await Promise.all([
        fetchEvaluationSummary({
          agent_id: agentFilter,
          campaign_id: campaignFilter,
          date_from: fromIso,
          date_to: toIso,
        }),
        campaignFilter !== 'all' || agentFilter !== 'all'
          ? fetchEvaluationSummary({ date_from: fromIso, date_to: toIso }).catch(() => null)
          : Promise.resolve(null),
      ]);
      setSummary(filteredRes);
      setGlobalSummary(allRes || filteredRes);
    } catch (err) {
      setSummaryError(err instanceof Error ? err.message : 'Failed to load evaluation summary.');
    } finally {
      setSummaryLoading(false);
    }
  }, [activeCompanyId, agentFilter, campaignFilter, dateFrom, dateTo]);

  const loadCalibration = useCallback(async () => {
    setCalLoading(true);
    setCalError(null);
    try {
      const res = await fetchCalibrationReport();
      setCalReport(res.report);
      setCalRecords(res.calibrations || []);
    } catch (err) {
      setCalError(err instanceof Error ? err.message : 'Failed to load calibration data.');
    } finally {
      setCalLoading(false);
    }
  }, [activeCompanyId]);

  const loadProfiles = useCallback(async () => {
    setProfilesLoading(true);
    try {
      const res = await fetchEvaluationProfiles();
      setDefaultProfile(res.default_profile);
      setProfiles(res.profiles || []);
    } catch {
      // Non-fatal
    } finally {
      setProfilesLoading(false);
    }
  }, [activeCompanyId]);

  useEffect(() => {
    if (!hasAccess) return;
    loadAgentsAndCampaigns();
    loadProfiles();
  }, [hasAccess, loadAgentsAndCampaigns, loadProfiles]);

  useEffect(() => {
    if (!hasAccess) return;
    loadResults();
    loadSummary();
  }, [hasAccess, loadResults, loadSummary]);

  useEffect(() => {
    if (!hasAccess || activeTab !== 'calibration') return;
    loadCalibration();
  }, [hasAccess, activeTab, loadCalibration]);

  const topRef = useRef<HTMLDivElement | null>(null);

  const latestEvaluatedAt = useMemo(() => {
    let maxTs = '';
    for (const r of results) {
      if (r.evaluated_at && r.evaluated_at > maxTs) {
        maxTs = r.evaluated_at;
      }
    }
    return maxTs || null;
  }, [results]);

  const scrollToTop = useCallback(() => {
    topRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    if (typeof window !== 'undefined') {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  }, []);

  const openInteractionDetail = useCallback(async (interactionId: string, appId?: string | null) => {
    scrollToTop();
    setActiveInteractionId(interactionId);
    setDetailLoading(true);
    setDetailError(null);
    try {
      const res = await fetchInteractionEvaluationDetail(interactionId, appId);
      setDetail(res);
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : 'Failed to load evaluation details.');
      setDetail(null);
    } finally {
      setDetailLoading(false);
    }
  }, [activeCompanyId]);

  const handleReEvaluate = async (item: InteractionEvaluationResult) => {
    setReEvaluating(true);
    setToastMsg(null);
    try {
      const res = await triggerEvaluationRun({
        interaction_id: item.interaction_id,
        app_id: item.agent_id || undefined,
        force_rerun: true,
        profile: defaultProfile || undefined,
      });
      setToastMsg(`Re-evaluation queued (Run ${res.run_id.slice(0, 8)}). Refresh shortly to compare versions.`);
      await loadResults();
      await openInteractionDetail(item.interaction_id, item.agent_id);
    } catch (err) {
      setToastMsg(err instanceof Error ? err.message : 'Failed to queue re-evaluation.');
    } finally {
      setReEvaluating(false);
    }
  };

  const failedInteractionIds = useMemo(
    () => results.filter((r) => r.decision === 'FAIL').map((r) => r.interaction_id),
    [results]
  );

  if (!hasAccess) {
    return (
      <div className="max-w-4xl mx-auto p-8">
        <div className="bg-white border border-slate-200 rounded-lg p-6 text-sm text-slate-600">
          You do not have permission to access Voice Agent Evaluations.
        </div>
      </div>
    );
  }

  return (
    <div
      ref={topRef}
      className="relative overflow-x-hidden min-h-[calc(100vh-4rem)] bg-[#F4F7FC] text-[#0F172A] font-sans"
    >
      {/* Subtle Blue Ambient Background */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 overflow-hidden z-0"
      >
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_80%_50%_at_50%_-10%,rgba(37,99,235,0.07),transparent)]" />
        <div className="absolute -top-24 -left-24 w-96 h-96 rounded-full bg-blue-200/20 blur-3xl" />
        <div className="absolute top-32 -right-24 w-80 h-80 rounded-full bg-sky-200/20 blur-3xl" />
      </div>

      {/* Floating Frosted-Glass Header & Segmented Navigation */}
      <div className="sticky top-3 z-20 max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pt-3">
        <header className="rounded-[16px] bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 shadow-[0_8px_30px_-10px_rgba(15,23,42,0.07),0_1px_3px_0_rgba(15,23,42,0.03)] px-4 sm:px-6 py-4 transition-all duration-200 motion-reduce:transition-none">
          <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3 pb-3.5 border-b border-[#E2E8F0]/70">
            <div className="min-w-0">
              <div className="flex items-center gap-2.5 flex-wrap">
                <h1 className="text-lg font-semibold tracking-tight text-[#0F172A]">
                  Voice Agent Evaluations
                </h1>
                {latestEvaluatedAt && (
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-[#F4F7FC] border border-[#E2E8F0] text-[#64748B] whitespace-nowrap">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                    Last eval: {formatDateTime(latestEvaluatedAt)}
                  </span>
                )}
              </div>
              <p className="text-xs text-[#64748B] mt-0.5 truncate">
                DeepEval root-cause analysis, deterministic checks, and human calibration
              </p>
            </div>

            <div className="flex flex-wrap sm:flex-nowrap items-center gap-2 shrink-0">
              {activeTab !== 'overview' && (
                <div className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[10px] border border-[#E2E8F0] bg-white/90 text-xs text-[#0F172A] shadow-2xs">
                  <Calendar className="w-3.5 h-3.5 text-[#64748B] shrink-0" />
                  <input
                    type="date"
                    value={dateFrom}
                    onChange={(e) => {
                      setDateFrom(e.target.value);
                      setPage(1);
                    }}
                    aria-label="Date from"
                    className="bg-transparent focus:outline-none text-xs w-[112px]"
                  />
                  <span className="text-slate-300">–</span>
                  <input
                    type="date"
                    value={dateTo}
                    onChange={(e) => {
                      setDateTo(e.target.value);
                      setPage(1);
                    }}
                    aria-label="Date to"
                    className="bg-transparent focus:outline-none text-xs w-[112px]"
                  />
                </div>
              )}

              <button
                type="button"
                onClick={() => {
                  loadResults();
                  loadSummary();
                  if (activeTab === 'calibration') loadCalibration();
                }}
                className="px-3 py-1.5 rounded-[10px] border border-[#E2E8F0] bg-white/90 hover:bg-white text-xs font-medium text-[#0F172A] inline-flex items-center gap-1.5 shadow-2xs transition-all duration-200 motion-reduce:transition-none whitespace-nowrap"
              >
                <RefreshCw className="w-3.5 h-3.5 text-[#64748B]" /> Refresh
              </button>

              <button
                type="button"
                onClick={() => setRunModalOpen(true)}
                className="px-3.5 py-1.5 rounded-[10px] bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-xs font-medium inline-flex items-center gap-1.5 shadow-sm shadow-blue-600/15 transition-all duration-200 motion-reduce:transition-none whitespace-nowrap"
              >
                <Play className="w-3.5 h-3.5" /> Run Evaluation
              </button>
            </div>
          </div>

          <nav aria-label="Evaluation sections" className="pt-3 flex items-center">
            <div className="inline-flex items-center gap-1 p-1 rounded-[12px] bg-[#F4F7FC] border border-[#E2E8F0]/80 overflow-x-auto max-w-full">
              {(
                [
                  ['overview', 'Overview'],
                  ['call_evaluations', 'Call Evaluations'],
                  ['root_causes', 'Root Causes'],
                  ['calibration', 'Calibration'],
                  ['simulator', 'Simulator & A/B'],
                  ['profiles', 'Evaluation Profiles'],
                ] as Array<[MainTab, string]>
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setActiveTab(key)}
                  className={`px-3 py-1.5 rounded-[9px] text-xs font-medium whitespace-nowrap transition-all duration-200 motion-reduce:transition-none ${
                    activeTab === key
                      ? 'bg-[#EFF6FF] text-[#2563EB] border border-blue-200/80 shadow-2xs'
                      : 'text-[#64748B] hover:text-[#0F172A] hover:bg-white/70 border border-transparent'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </nav>
        </header>
      </div>

      {/* Main Content */}
      <main className="relative z-10 max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-5">
        {toastMsg && (
          <div className="px-3.5 py-2.5 rounded-md bg-blue-50 border border-blue-200 text-xs text-slate-800 flex items-center justify-between">
            <span>{toastMsg}</span>
            <button
              type="button"
              onClick={() => setToastMsg(null)}
              className="text-slate-500 hover:text-slate-800 ml-3"
            >
              Dismiss
            </button>
          </div>
        )}

        {activeTab === 'overview' && (
          <OverviewTab
            summary={summary}
            globalSummary={globalSummary}
            loading={summaryLoading}
            error={summaryError}
            recentResults={results}
            recentTotal={total}
            recentLoading={resultsLoading}
            reviewedIds={reviewedInteractionIds}
            agents={agents}
            campaigns={campaigns}
            agentFilter={agentFilter}
            campaignFilter={campaignFilter}
            decisionFilter={decisionFilter}
            searchQuery={searchQuery}
            onAgentFilterChange={(v) => {
              setAgentFilter(v);
              setPage(1);
            }}
            onCampaignFilterChange={(v) => {
              setCampaignFilter(v);
              setPage(1);
            }}
            onDecisionFilterChange={(v) => {
              setDecisionFilter(v);
              setPage(1);
            }}
            onSearchChange={(v) => {
              setSearchQuery(v);
              setPage(1);
            }}
            onInspectInteraction={(iid, aid) => {
              setActiveTab('call_evaluations');
              openInteractionDetail(iid, aid);
            }}
          />
        )}

        {activeTab === 'call_evaluations' && (
          <CallEvaluationsTab
            items={results}
            total={total}
            page={page}
            totalPages={totalPages}
            loading={resultsLoading}
            error={resultsError}
            agents={agents}
            campaigns={campaigns}
            agentFilter={agentFilter}
            campaignFilter={campaignFilter}
            decisionFilter={decisionFilter}
            searchQuery={searchQuery}
            sortBy={sortBy}
            sortDir={sortDir}
            selectedIds={selectedIds}
            activeInteractionId={activeInteractionId}
            detail={detail}
            detailLoading={detailLoading}
            detailError={detailError}
            reEvaluating={reEvaluating}
            reviewedIds={reviewedInteractionIds}
            onAddReview={(row) => {
              scrollToTop();
              setReviewTarget(row);
              setActiveTab('calibration');
            }}
            onAgentFilterChange={(v) => {
              setAgentFilter(v);
              setPage(1);
            }}
            onCampaignFilterChange={(v) => {
              setCampaignFilter(v);
              setPage(1);
            }}
            onDecisionFilterChange={(v) => {
              setDecisionFilter(v);
              setPage(1);
            }}
            onSearchChange={(v) => {
              setSearchQuery(v);
              setPage(1);
            }}
            onSortChange={(col) => {
              if (sortBy === col) {
                setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
              } else {
                setSortBy(col);
                setSortDir('desc');
              }
            }}
            onPageChange={setPage}
            onToggleSelect={(id) =>
              setSelectedIds((prev) =>
                prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
              )
            }
            onToggleSelectAll={() => {
              const visibleIds = results.map((r) => r.interaction_id);
              const allChecked = visibleIds.every((id) => selectedIds.includes(id));
              setSelectedIds(allChecked ? [] : visibleIds);
            }}
            onSelectRow={(row) => openInteractionDetail(row.interaction_id, row.agent_id)}
            onCloseDetail={() => {
              setActiveInteractionId(null);
              setDetail(null);
            }}
            onReEvaluate={handleReEvaluate}
            onCalibrationSubmitted={() => {
              loadCalibration();
            }}
          />
        )}

        {activeTab === 'root_causes' && (
          <RootCausesTab
            summary={summary}
            results={results}
            loading={summaryLoading || resultsLoading}
            campaigns={campaigns}
            campaignFilter={campaignFilter}
            onCampaignFilterChange={(v) => {
              setCampaignFilter(v);
              setPage(1);
            }}
            onInspectInteraction={(iid) => {
              setActiveTab('call_evaluations');
              openInteractionDetail(iid);
            }}
          />
        )}

        {activeTab === 'calibration' && (
          <CalibrationTab
            report={calReport}
            calibrations={calRecords}
            results={results}
            loading={calLoading}
            error={calError}
            reviewTarget={reviewTarget}
            onClearReviewTarget={() => setReviewTarget(null)}
            onReviewSubmitted={() => {
              loadCalibration();
            }}
            onInspectInteraction={(iid) => {
              setActiveTab('call_evaluations');
              openInteractionDetail(iid);
            }}
          />
        )}

        {activeTab === 'simulator' && (
          <SimulatorRegressionTab
            campaigns={campaigns}
            defaultBrandName={defaultProfile?.expected_brand_name || 'Lucid'}
          />
        )}

        {activeTab === 'profiles' && (
          <EvaluationProfilesTab
            defaultProfile={defaultProfile}
            profiles={profiles}
            loading={profilesLoading}
            onProfilesChanged={loadProfiles}
          />
        )}
      </main>

      <RunEvaluationModal
        open={runModalOpen}
        onClose={() => setRunModalOpen(false)}
        agents={agents}
        campaigns={campaigns}
        selectedInteractionIds={selectedIds}
        failedInteractionIds={failedInteractionIds}
        dateFrom={dateFrom}
        dateTo={dateTo}
        profiles={profiles}
        defaultProfile={defaultProfile}
        onCompleted={() => {
          loadResults();
          loadSummary();
        }}
      />
    </div>
  );
}
