"use client";

import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  PhoneOutgoing,
  X,
} from 'lucide-react';
import {
  executeOutboundCampaign,
  type OutboundCampaignExecuteResponse,
  type VoiceExperienceCampaignDetail,
} from '@/lib/voice/experience-api';

interface OutboundExecutionModalProps {
  campaign: VoiceExperienceCampaignDetail;
  isOpen: boolean;
  onClose: () => void;
  onExecuted?: (result: OutboundCampaignExecuteResponse) => void;
}

export const OutboundExecutionModal: React.FC<OutboundExecutionModalProps> = ({
  campaign,
  isOpen,
  onClose,
  onExecuted,
}) => {
  const [cohortName, setCohortName] = useState('');
  const [phonesText, setPhonesText] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<OutboundCampaignExecuteResponse | null>(null);

  useEffect(() => {
    if (!isOpen) {
      setCohortName('');
      setPhonesText('');
      setConfirmed(false);
      setSubmitting(false);
      setError(null);
      setResult(null);
    }
  }, [isOpen]);

  if (!isOpen) return null;

  const parseRecipients = () => {
    return phonesText
      .split(/[\n,;]+/)
      .map((line) => line.trim())
      .filter(Boolean)
      .map((phone_number) => ({ phone_number }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setError(null);

    const recipients = parseRecipients();
    if (recipients.length === 0) {
      setError('Enter at least one recipient phone number in E.164 format (e.g. +919876543210).');
      return;
    }
    const invalid = recipients.find((r) => !/^\+[1-9]\d{6,14}$/.test(r.phone_number));
    if (invalid) {
      setError(`Invalid phone number "${invalid.phone_number}". Use E.164 format (e.g. +919876543210).`);
      return;
    }
    if (!cohortName.trim()) {
      setError('Please provide a batch/cohort name for this outbound execution.');
      return;
    }
    if (!confirmed) {
      setError('Please confirm outbound campaign execution.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await executeOutboundCampaign(campaign.campaign_id, {
        cohort_name: cohortName.trim(),
        recipients,
        confirm_execution: true,
      });
      setResult(res);
      onExecuted?.(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to execute outbound campaign.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-[2px] flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
    >
      <div className="w-full max-w-lg bg-white rounded-2xl border border-slate-200 shadow-xl overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between bg-slate-50/70">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-blue-50 border border-blue-100 flex items-center justify-center">
              <PhoneOutgoing className="w-4 h-4 text-blue-600" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Execute Outbound Campaign</h2>
              <p className="text-xs text-slate-500">{campaign.name}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {result ? (
          <div className="p-6 space-y-4">
            <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-4 flex items-start gap-3">
              <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
              <div className="space-y-1 text-xs text-emerald-900">
                <div className="font-semibold text-sm">Outbound Batch Queued</div>
                <p>{result.message}</p>
                <div className="pt-1 text-emerald-800">
                  Batch: <strong>{result.cohort_name}</strong> · Recipients:{' '}
                  <strong>{result.recipient_count}</strong>
                </div>
              </div>
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 rounded-xl bg-blue-600 text-white text-sm font-medium hover:bg-blue-700"
              >
                Done
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="p-6 space-y-4">
            <div className="rounded-xl bg-slate-50 border border-slate-200/80 p-3.5 text-xs space-y-1">
              <div className="flex justify-between">
                <span className="text-slate-500">Campaign</span>
                <span className="font-medium text-slate-900">{campaign.name}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Agent</span>
                <span className="font-medium text-slate-900">
                  {campaign.agent_name || 'Sarvam Voice Agent'}
                </span>
              </div>
              {campaign.schedule_summary && (
                <div className="flex justify-between">
                  <span className="text-slate-500">Schedule</span>
                  <span className="font-medium text-slate-900">{campaign.schedule_summary}</span>
                </div>
              )}
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">
                Batch / Cohort Name
              </label>
              <input
                type="text"
                value={cohortName}
                onChange={(e) => setCohortName(e.target.value)}
                placeholder="e.g. Afternoon Follow-up Wave 1"
                disabled={submitting}
                required
                className="w-full px-3.5 py-2 text-sm border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-600"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">
                Recipient Phone Numbers (E.164, one per line or comma-separated)
              </label>
              <textarea
                rows={4}
                value={phonesText}
                onChange={(e) => setPhonesText(e.target.value)}
                placeholder={"+919876543210\n+919811112222"}
                disabled={submitting}
                required
                className="w-full px-3.5 py-2 text-sm font-mono border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-600"
              />
            </div>

            <label className="flex items-start gap-2.5 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
                disabled={submitting}
                className="mt-0.5 rounded border-slate-300 text-blue-600"
              />
              <span className="text-xs text-slate-700 leading-relaxed">
                I confirm I want to dispatch live outbound calls to these recipients using{' '}
                <strong>{campaign.name}</strong>.
              </span>
            </label>

            {error && (
              <div className="rounded-xl bg-red-50 border border-red-200 px-3.5 py-2.5 flex items-start gap-2 text-xs text-red-700">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{error}</span>
              </div>
            )}

            <div className="flex items-center justify-end gap-3 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={onClose}
                disabled={submitting}
                className="px-4 py-2 text-sm font-medium text-slate-700 bg-white border border-slate-200 rounded-xl hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting || !confirmed || !phonesText.trim() || !cohortName.trim()}
                className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-xl hover:bg-blue-700 disabled:opacity-50"
              >
                {submitting ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" />
                    Dispatching...
                  </>
                ) : (
                  <>
                    <PhoneOutgoing className="w-4 h-4" />
                    Confirm &amp; Execute Calls
                  </>
                )}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
};
