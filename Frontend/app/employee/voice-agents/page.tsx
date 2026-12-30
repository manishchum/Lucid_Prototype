"use client";

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import {
  Activity,
  AlertCircle,
  ArrowRight,
  AudioLines,
  Bot,
  Clock,
  Globe,
  Headset,
  PhoneOutgoing,
  RefreshCw,
  Search,
  Sparkles,
} from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';
import { useTenant } from '@/contexts/tenant-context';
import {
  fetchExperienceCampaigns,
  type VoiceExperienceCampaignCard,
  type VoiceExperienceOverview,
} from '@/lib/voice/experience-api';

const STATUS_BADGE: Record<string, string> = {
  active: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  paused: 'bg-amber-50 text-amber-700 border-amber-200',
  scheduled: 'bg-blue-50 text-blue-700 border-blue-200',
  ended: 'bg-slate-100 text-slate-600 border-slate-200',
  cancelled: 'bg-red-50 text-red-700 border-red-200',
};

const DIFFICULTY_BADGE: Record<string, string> = {
  Easy: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  Medium: 'bg-amber-50 text-amber-700 border-amber-200',
  Hard: 'bg-red-50 text-red-700 border-red-200',
};

export default function EmployeeVoiceAgentsPage() {
  const { isDeveloper } = useAuth();
  const { activeCompanyId } = useTenant();
  const [campaigns, setCampaigns] = useState<VoiceExperienceCampaignCard[]>([]);
  const [overview, setOverview] = useState<VoiceExperienceOverview | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState<string>('');
  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [sortBy, setSortBy] = useState<'recent' | 'alphabetical'>('recent');

  const loadCampaigns = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchExperienceCampaigns(
        isDeveloper ? activeCompanyId || undefined : undefined
      );
      setCampaigns(res.items || []);
      setOverview(res.overview || null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load voice agent campaigns.');
    } finally {
      setLoading(false);
    }
  }, [activeCompanyId, isDeveloper]);

  useEffect(() => {
    void loadCampaigns();
  }, [loadCampaigns]);

  const categories = useMemo(() => {
    const set = new Set<string>();
    campaigns.forEach((c) => {
      if (c.category) set.add(c.category);
    });
    return Array.from(set).sort();
  }, [campaigns]);

  const filteredCampaigns = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = campaigns.filter((c) => {
      if (c.status === 'ended') return false;
      if (categoryFilter !== 'all' && c.category !== categoryFilter) return false;
      if (statusFilter !== 'all' && c.status !== statusFilter) return false;
      if (q) {
        const hay = `${c.name} ${c.description || ''} ${c.agent_name || ''} ${c.category}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (sortBy === 'alphabetical') {
      return [...list].sort((a, b) => a.name.localeCompare(b.name));
    }
    return [...list].sort((a, b) => {
      const ta = Date.parse(a.updated_at || a.created_at || '') || 0;
      const tb = Date.parse(b.updated_at || b.created_at || '') || 0;
      return tb - ta;
    });
  }, [campaigns, categoryFilter, searchQuery, sortBy, statusFilter]);

  return (
    <div className="min-h-screen bg-slate-50/60">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
        {/* Hero Section */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 shadow-sm">
          <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
            <div className="space-y-3 max-w-2xl">
              {/* <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-purple-50 border border-purple-100 text-xs font-medium text-purple-700">
                <Sparkles className="w-3.5 h-3.5" />
                Outbound Voice Campaigns
              </div> */}
              <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-slate-900">
                Voice Agents
              </h1>
              <p className="text-sm sm:text-base text-slate-600 leading-relaxed">
                Browse authorized outbound voice campaigns and review your calling details
              </p>
            </div>

            {/* Subtle Voice-Wave Visual */}
            <div className="flex items-center gap-4 self-start lg:self-center bg-slate-50 border border-slate-200/80 rounded-2xl px-5 py-4">
              <div className="w-11 h-11 rounded-xl bg-blue-50 border border-blue-100 flex items-center justify-center shrink-0">
                <AudioLines className="w-5 h-5 text-blue-600" />
              </div>
              <div className="space-y-1">
                <div className="flex items-end gap-1 h-5" aria-hidden="true">
                  {[8, 16, 11, 20, 14, 18, 10, 15].map((h, i) => (
                    <span
                      key={i}
                      className="w-1 rounded-full bg-blue-500/75"
                      style={{ height: `${h}px` }}
                    />
                  ))}
                </div>
                <div className="text-xs font-medium text-slate-700">Live Conversational Audio</div>
              </div>
            </div>
          </div>

          {/* Campaign Overview Stats (only when backend data is available) */}
          {overview && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mt-6 pt-6 border-t border-slate-100">
              <div className="rounded-xl bg-slate-50/80 border border-slate-200/70 p-4">
                <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                  <span>Total Available Campaigns</span>
                  <PhoneOutgoing className="w-4 h-4 text-blue-600" />
                </div>
                <div className="text-2xl font-semibold text-slate-900 mt-1.5">
                  {overview.total_available_campaigns}
                </div>
              </div>
              <div className="rounded-xl bg-slate-50/80 border border-slate-200/70 p-4">
                <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                  <span>Active Campaigns</span>
                  <Activity className="w-4 h-4 text-emerald-600" />
                </div>
                <div className="text-2xl font-semibold text-slate-900 mt-1.5">
                  {overview.active_campaigns}
                </div>
              </div>
              {/* <div className="rounded-xl bg-slate-50/80 border border-slate-200/70 p-4">
                <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                  <span>Ready for Execution</span>
                  <Headset className="w-4 h-4 text-purple-600" />
                </div>
                <div className="text-2xl font-semibold text-slate-900 mt-1.5">
                  {overview.ready_for_execution}
                </div>
              </div> */}
              {/* <div className="rounded-xl bg-slate-50/80 border border-slate-200/70 p-4">
                <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                  <span>Recently Added</span>
                  <Clock className="w-4 h-4 text-slate-500" />
                </div>
                <div className="text-2xl font-semibold text-slate-900 mt-1.5">
                  {overview.recently_added}
                </div>
              </div> */}
            </div>
          )}
        </section>

        {/* Search and Filters */}
        <section className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-col md:flex-row gap-3 items-stretch md:items-center">
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search by campaign name, description, or agent..."
              className="w-full pl-10 pr-3 py-2 text-sm border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-600"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              aria-label="Filter by category"
              className="px-3 py-2 text-sm border border-slate-200 rounded-xl bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
            >
              <option value="all">All Categories</option>
              {categories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>

            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              aria-label="Filter by status"
              className="px-3 py-2 text-sm border border-slate-200 rounded-xl bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
            >
              <option value="all">All Statuses</option>
              <option value="active">Active</option>
              <option value="paused">Paused</option>
              <option value="scheduled">Scheduled</option>
            </select>

            {/* <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as 'recent' | 'alphabetical')}
              aria-label="Sort campaigns"
              className="px-3 py-2 text-sm border border-slate-200 rounded-xl bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
            >
              <option value="recent">Recently Added</option>
              <option value="alphabetical">Alphabetical (A–Z)</option>
            </select> */}

            <button
              type="button"
              onClick={() => void loadCampaigns()}
              disabled={loading}
              className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium border border-slate-200 rounded-xl bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>
        </section>

        {/* Error State */}
        {error && (
          <div className="bg-red-50 border border-red-200 rounded-2xl p-4 flex items-start gap-3">
            <AlertCircle className="w-5 h-5 text-red-600 shrink-0 mt-0.5" />
            <div className="flex-1">
              <h3 className="text-sm font-semibold text-red-900">Unable to load voice agents</h3>
              <p className="text-sm text-red-700 mt-0.5">{error}</p>
            </div>
            <button
              type="button"
              onClick={() => void loadCampaigns()}
              className="px-3 py-1.5 text-xs font-medium bg-red-600 text-white rounded-lg hover:bg-red-700"
            >
              Retry
            </button>
          </div>
        )}

        {/* Loading State */}
        {loading ? (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {[1, 2, 3].map((i) => (
              <div
                key={i}
                className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4 animate-pulse"
              >
                <div className="flex items-center justify-between">
                  <div className="w-10 h-10 rounded-xl bg-slate-100" />
                  <div className="w-16 h-5 rounded-full bg-slate-100" />
                </div>
                <div className="h-5 w-2/3 bg-slate-100 rounded" />
                <div className="h-10 w-full bg-slate-100 rounded" />
                <div className="h-9 w-full bg-slate-100 rounded-xl" />
              </div>
            ))}
          </div>
        ) : filteredCampaigns.length === 0 ? (
          /* Empty State */
          <div className="bg-white rounded-2xl border border-slate-200 p-12 text-center space-y-3">
            <div className="w-12 h-12 rounded-2xl bg-slate-100 flex items-center justify-center mx-auto">
              <AudioLines className="w-6 h-6 text-slate-400" />
            </div>
            <h3 className="text-base font-semibold text-slate-900">
              No outbound campaigns assigned
            </h3>
            <p className="text-sm text-slate-500 max-w-md mx-auto">
              {campaigns.length === 0
                ? 'No outbound voice campaigns are currently allocated to your account. Contact your administrator for access.'
                : 'No campaigns match your current search or filter criteria. Try clearing your filters.'}
            </p>
          </div>
        ) : (
          /* Campaign Discovery Grid */
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {filteredCampaigns.map((camp) => {
              const statusStyle =
                STATUS_BADGE[camp.status] || 'bg-slate-100 text-slate-700 border-slate-200';
              return (
                <article
                  key={camp.campaign_id}
                  className="bg-white rounded-2xl border border-slate-200 p-6 flex flex-col justify-between hover:border-blue-300 hover:shadow-md transition-all"
                >
                  <div className="space-y-4">
                    <div className="flex items-start justify-between gap-3">
                      <div className="w-10 h-10 rounded-xl bg-blue-50 border border-blue-100 flex items-center justify-center shrink-0">
                        <Headset className="w-5 h-5 text-blue-600" />
                      </div>
                      <div className="flex items-center gap-1.5 flex-wrap justify-end">
                        <span
                          className={`px-2.5 py-0.5 rounded-full text-xs font-medium capitalize border ${statusStyle}`}
                        >
                          {camp.status}
                        </span>
                        {camp.difficulty && (
                          <span
                            className={`px-2.5 py-0.5 rounded-full text-xs font-medium border ${
                              DIFFICULTY_BADGE[camp.difficulty] ||
                              'bg-slate-100 text-slate-700 border-slate-200'
                            }`}
                          >
                            {camp.difficulty} Difficulty
                          </span>
                        )}
                      </div>
                    </div>

                    <div>
                      <div className="text-xs font-medium text-purple-700 mb-1">
                        {camp.category}
                      </div>
                      <h2 className="text-base font-semibold text-slate-900 line-clamp-1">
                        {camp.name}
                      </h2>
                      {camp.description && (
                        <p className="text-sm text-slate-600 mt-1.5 line-clamp-2 min-h-[2.5rem]">
                          {camp.description}
                        </p>
                      )}
                    </div>

                    {(camp.supported_languages.length > 0 || camp.estimated_duration_minutes) && (
                      <div className="space-y-2 pt-3 border-t border-slate-100 text-xs text-slate-600">
                        {camp.supported_languages.length > 0 && (
                          <div className="flex items-center gap-2">
                            <Globe className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                            <span className="truncate">{camp.supported_languages.join(', ')}</span>
                          </div>
                        )}
                        {camp.estimated_duration_minutes && (
                          <div className="flex items-center gap-2">
                            <Clock className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                            <span>~{camp.estimated_duration_minutes} min conversation</span>
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  <div className="pt-5 mt-5 border-t border-slate-100">
                    <Link
                      href={`/employee/voice-agents/${encodeURIComponent(camp.campaign_id)}`}
                      className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-blue-600 text-white text-sm font-medium hover:bg-blue-700 transition-colors"
                    >
                      Explore Campaign
                      <ArrowRight className="w-4 h-4" />
                    </Link>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
