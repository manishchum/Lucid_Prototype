'use client';

import React from 'react';
import { Lock } from 'lucide-react';
import type { EvaluationProfileConfig } from '@/lib/voice/evaluations-api';
import { formatMetricName } from './eval-ui-helpers';

interface EvaluationProfilesTabProps {
  defaultProfile: EvaluationProfileConfig | null;
  profiles: EvaluationProfileConfig[];
  loading: boolean;
}

export function EvaluationProfilesTab({
  defaultProfile,
  loading,
}: EvaluationProfilesTabProps) {
  if (loading) {
    return (
      <div className="bg-white border border-slate-200 rounded-lg p-8 text-center text-sm text-slate-500">
        Loading evaluation profiles...
      </div>
    );
  }

  return (
    <div className="space-y-5 text-xs">
      <div className="p-4 rounded-[16px] border border-[#E2E8F0]/80 bg-white/75 backdrop-blur-[18px] text-[#64748B] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.04)]">
        Evaluation rules follow a strict 3-tier hierarchy. Global critical guardrails (PII protection,
        provider-disclosure prohibition, and security restrictions) are locked and cannot be
        overridden by agent or campaign profiles.
      </div>

      {/* Tier 1: Global Rules */}
      <section className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Lock className="w-3.5 h-3.5 text-slate-500" />
            <h3 className="text-sm font-semibold text-slate-900">1. Global Rules (Locked)</h3>
          </div>
          {defaultProfile && (
            <span className="font-mono text-slate-500">
              {defaultProfile.name} v{defaultProfile.version}
            </span>
          )}
        </div>

        <ul className="list-disc pl-5 space-y-1 text-slate-700">
          {(defaultProfile?.guardrails || []).map((g, i) => (
            <li key={i}>{g}</li>
          ))}
        </ul>

        {defaultProfile?.thresholds && (
          <div className="pt-2 border-t border-slate-100 flex flex-wrap gap-3">
            {Object.entries(defaultProfile.thresholds).map(([metric, thr]) => (
              <span
                key={metric}
                className="px-2 py-1 rounded border border-slate-200 bg-slate-50 text-slate-700 font-mono"
              >
                {formatMetricName(metric)}: ≥ {Math.round(thr * 100)}%
              </span>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
