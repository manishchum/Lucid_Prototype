"use client";

import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  Clock,
  Eye,
  Loader2,
  RefreshCw,
  Volume2,
  X,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useTenant } from '@/contexts/tenant-context';
import {
  fetchSurveyExecutionDetail,
  fetchSurveyExecutions,
  type SurveyExecutionDetail,
  type SurveyExecutionItem,
} from '@/lib/voice/survey-api';

interface VoiceSurveyResultsViewProps {
  initialBatchId?: string;
}

export const VoiceSurveyResultsView: React.FC<VoiceSurveyResultsViewProps> = ({ initialBatchId }) => {
  const { activeCompanyId } = useTenant();
  const [items, setItems] = useState<SurveyExecutionItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [batchFilter, setBatchFilter] = useState<string>(initialBatchId || '');

  const [detail, setDetail] = useState<SurveyExecutionDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);

  const loadExecutions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchSurveyExecutions({
        company_id: activeCompanyId || undefined,
        batch_id: batchFilter || undefined,
        status: statusFilter,
        limit: 100,
      });
      setItems(res.items || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load survey call history.');
    } finally {
      setLoading(false);
    }
  }, [activeCompanyId, batchFilter, statusFilter]);

  useEffect(() => {
    void loadExecutions();
  }, [loadExecutions]);

  const openDetail = async (id: string) => {
    setDetailLoading(true);
    try {
      const d = await fetchSurveyExecutionDetail(id);
      setDetail(d);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load execution detail.');
    } finally {
      setDetailLoading(false);
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Voice Survey Results & Call History</h1>
          <p className="text-sm text-slate-500">
            Track call outcomes, retry attempts, transcripts, survey output variables, and private recordings.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {batchFilter && (
            <Button variant="outline" size="sm" onClick={() => setBatchFilter('')}>
              Clear Batch Filter
            </Button>
          )}
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm"
          >
            <option value="all">All Statuses</option>
            <option value="queued">Queued</option>
            <option value="completed">Completed</option>
            <option value="partial">Partial</option>
            <option value="failed">Failed</option>
          </select>
          <Button variant="outline" size="sm" onClick={() => void loadExecutions()} className="gap-1.5">
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </Button>
        </div>
      </div>

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg text-sm flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        {loading ? (
          <div className="p-8 flex items-center justify-center text-slate-500 text-sm gap-2">
            <Loader2 className="w-4 h-4 animate-spin" /> Loading call executions...
          </div>
        ) : items.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No voice survey call executions found.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Employee</th>
                  <th className="px-4 py-3">Department</th>
                  <th className="px-4 py-3">Phone</th>
                  <th className="px-4 py-3">Campaign</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Attempt</th>
                  <th className="px-4 py-3">Duration</th>
                  <th className="px-4 py-3">Output Variables</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3">
                      <div className="font-medium text-slate-900">{item.recipient_name || '—'}</div>
                      <div className="font-mono text-xs text-slate-400">
                        {item.employee_user_id ? `${item.employee_user_id.slice(0, 8)}…` : 'External'}
                      </div>
                    </td>
                    <td className="px-4 py-3">{item.department_name_snapshot || '—'}</td>
                    <td className="px-4 py-3 font-mono text-xs">{item.recipient_phone}</td>
                    <td className="px-4 py-3">{item.campaign_name || '—'}</td>
                    <td className="px-4 py-3">
                      <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs bg-slate-100 text-slate-700">
                        {item.connectivity_status || item.completion_status}
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs">#{item.retry_attempt + 1}</td>
                    <td className="px-4 py-3 text-xs">
                      {item.duration_seconds != null ? `${Math.round(item.duration_seconds)}s` : '—'}
                    </td>
                    <td className="px-4 py-3 text-xs font-mono max-w-[200px] truncate">
                      {item.output_agent_variables ? JSON.stringify(item.output_agent_variables) : '—'}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Button variant="ghost" size="sm" onClick={() => void openDetail(item.id)} className="gap-1">
                        <Eye className="w-3.5 h-3.5" /> Inspect
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {(detail || detailLoading) && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <div className="bg-white rounded-xl max-w-2xl w-full max-h-[85vh] overflow-y-auto p-6 space-y-4 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                {detailLoading ? 'Loading Execution…' : `${detail?.recipient_name || 'Execution'} — Call Details`}
              </h3>
              <button type="button" onClick={() => setDetail(null)}>
                <X className="w-4 h-4 text-slate-500" />
              </button>
            </div>

            {detailLoading ? (
              <div className="py-8 flex items-center justify-center text-slate-500 gap-2">
                <Loader2 className="w-4 h-4 animate-spin" /> Loading…
              </div>
            ) : detail ? (
              <div className="space-y-4 text-sm">
                <div className="grid grid-cols-2 gap-3 bg-slate-50 p-3 rounded-lg">
                  <div><span className="text-slate-500">Status:</span> <strong>{detail.connectivity_status || detail.completion_status}</strong></div>
                  <div><span className="text-slate-500">Duration:</span> {detail.duration_seconds != null ? `${Math.round(detail.duration_seconds)}s` : '—'}</div>
                  <div><span className="text-slate-500">Interaction ID:</span> <span className="font-mono text-xs">{detail.interaction_id || '—'}</span></div>
                  <div><span className="text-slate-500">Attempt ID:</span> <span className="font-mono text-xs">{detail.attempt_id || '—'}</span></div>
                </div>

                {detail.signed_recording_url && (
                  <div className="space-y-1.5">
                    <div className="text-xs font-medium text-slate-600 flex items-center gap-1.5">
                      <Volume2 className="w-3.5 h-3.5" /> Recording (Signed URL)
                    </div>
                    <audio controls className="w-full" src={detail.signed_recording_url} />
                  </div>
                )}

                <div>
                  <div className="text-xs font-medium text-slate-600 mb-1">Output Agent Variables (Survey Answers)</div>
                  <pre className="bg-slate-900 text-slate-100 p-3 rounded-lg text-xs overflow-x-auto">
                    {JSON.stringify(detail.output_agent_variables || {}, null, 2)}
                  </pre>
                </div>

                <div>
                  <div className="text-xs font-medium text-slate-600 mb-1">Transcript</div>
                  {detail.interaction_transcript && detail.interaction_transcript.length > 0 ? (
                    <div className="space-y-2 max-h-56 overflow-y-auto border border-slate-200 rounded-lg p-3">
                      {detail.interaction_transcript.map((turn, idx) => (
                        <div key={idx} className="text-xs">
                          <span className="font-semibold uppercase text-slate-700">{turn.role}: </span>
                          <span className="text-slate-800">{turn.en_text}</span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="text-xs text-slate-400">No transcript available.</div>
                  )}
                </div>

                {detail.attempts.length > 0 && (
                  <div>
                    <div className="text-xs font-medium text-slate-600 mb-1 flex items-center gap-1">
                      <Clock className="w-3.5 h-3.5" /> Retry History ({detail.attempts.length})
                    </div>
                    <div className="space-y-1">
                      {detail.attempts.map((a) => (
                        <div key={a.id} className="text-xs flex items-center justify-between bg-slate-50 px-3 py-1.5 rounded">
                          <span>Attempt #{a.retry_attempt + 1} ({a.connectivity_status || a.completion_status})</span>
                          <span className="font-mono text-slate-500">{a.attempt_id || 'queued'}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
};
