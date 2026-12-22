"use client";

import React, { useState } from 'react';
import { BarChart3, ListOrdered, PhoneOutgoing, Sparkles } from 'lucide-react';
import { OutboundCampaignsDashboard } from '@/components/voice-agents/OutboundCampaignsDashboard';
import { StartAiCallingFlow } from '@/components/voice-agents/StartAiCallingFlow';
import { VoiceCallLogsView } from '@/components/voice-agents/VoiceCallLogsView';
import { VoiceSurveyResultsView } from '@/components/voice-agents/VoiceSurveyResultsView';
import { useAuth } from '@/contexts/auth-context';

export default function VoiceAgentsApp() {
  const { isDeveloper, isSuperAdmin, isAdmin, isManager, isManagerofUsers } = useAuth();
  const canManageGlobalCatalog = isDeveloper || isSuperAdmin;
  const canViewCampaigns = canManageGlobalCatalog || isAdmin || isManager || isManagerofUsers;
  const canStartCalling = isDeveloper || (!isSuperAdmin && (isAdmin || isManager || isManagerofUsers));
  const [section, setSection] = useState<'campaigns' | 'start_calling' | 'survey_results' | 'call_logs'>(
    canViewCampaigns ? 'campaigns' : 'call_logs'
  );
  const [resultsBatchId, setResultsBatchId] = useState<string | undefined>(undefined);

  return (
    <div className="min-h-[calc(100vh-4rem)] bg-slate-50/50 text-slate-900">
      <div className="bg-white border-b border-slate-200">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-4">
          <div className="flex items-center gap-6">
            {canViewCampaigns && (
              <button
                type="button"
                onClick={() => setSection('campaigns')}
                className={`py-3 text-sm font-medium border-b-2 inline-flex items-center gap-2 transition-colors ${
                  section === 'campaigns'
                    ? 'border-blue-600 text-blue-600'
                    : 'border-transparent text-slate-600 hover:text-slate-900'
                }`}
              >
                <PhoneOutgoing className="w-4 h-4" /> Outbound Campaigns
              </button>
            )}
            <button
              type="button"
              onClick={() => setSection('survey_results')}
              className={`py-3 text-sm font-medium border-b-2 inline-flex items-center gap-2 transition-colors ${
                section === 'survey_results'
                  ? 'border-blue-600 text-blue-600'
                  : 'border-transparent text-slate-600 hover:text-slate-900'
              }`}
            >
              <BarChart3 className="w-4 h-4" /> Survey Results
            </button>
            <button
              type="button"
              onClick={() => setSection('call_logs')}
              className={`py-3 text-sm font-medium border-b-2 inline-flex items-center gap-2 transition-colors ${
                section === 'call_logs'
                  ? 'border-blue-600 text-blue-600'
                  : 'border-transparent text-slate-600 hover:text-slate-900'
              }`}
            >
              <ListOrdered className="w-4 h-4" /> Call Logs
            </button>
          </div>

          {canStartCalling && (
            <button
              type="button"
              onClick={() => setSection('start_calling')}
              className="my-2 px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium inline-flex items-center gap-1.5 shadow-sm transition-colors"
            >
              <Sparkles className="w-4 h-4" /> Start AI Calling
            </button>
          )}
        </div>
      </div>

      {section === 'campaigns' && canViewCampaigns && <OutboundCampaignsDashboard />}
      {section === 'start_calling' && (
        <StartAiCallingFlow
          onViewResults={(batchId) => {
            setResultsBatchId(batchId);
            setSection('survey_results');
          }}
        />
      )}
      {section === 'survey_results' && <VoiceSurveyResultsView initialBatchId={resultsBatchId} />}
      {section === 'call_logs' && <VoiceCallLogsView />}
    </div>
  );
}
