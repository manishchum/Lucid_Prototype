"use client";

import React, { useEffect, useRef, useState } from 'react';
import { ListOrdered, PhoneOutgoing, Sparkles } from 'lucide-react';
import { OutboundCampaignsDashboard } from '@/components/voice-agents/OutboundCampaignsDashboard';
import { StartAiCallingFlow } from '@/components/voice-agents/StartAiCallingFlow';
import { VoiceCallLogsView } from '@/components/voice-agents/VoiceCallLogsView';
import { useAuth } from '@/contexts/auth-context';
import { syncSarvamVoiceData } from '@/lib/voice/outbound-api';

export default function VoiceAgentsApp() {
  const { isDeveloper, isSuperAdmin, isAdmin, isManager, isManagerofUsers } = useAuth();
  const canManageGlobalCatalog = isDeveloper || isSuperAdmin;
  const canSyncVoice = canManageGlobalCatalog || isAdmin;
  const canViewCampaigns = canManageGlobalCatalog || isAdmin || isManager || isManagerofUsers;
  const canStartCalling = isDeveloper || (!isSuperAdmin && (isAdmin || isManager || isManagerofUsers));
  const [section, setSection] = useState<'campaigns' | 'start_calling' | 'call_logs'>(
    canViewCampaigns ? 'campaigns' : 'call_logs'
  );
  const [syncTick, setSyncTick] = useState<number>(0);
  const didSyncRef = useRef<boolean>(false);

  useEffect(() => {
    if (!canSyncVoice || didSyncRef.current) return;
    didSyncRef.current = true;
    void syncSarvamVoiceData()
      .then(() => {
        setSyncTick((t) => t + 1);
      })
      .catch(() => {
        // Non-fatal: tabs still load from persisted DB state
      });
  }, [canSyncVoice]);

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
            {canStartCalling && (
              <button
                type="button"
                onClick={() => setSection('start_calling')}
                className={`py-3 text-sm font-medium border-b-2 inline-flex items-center gap-2 transition-colors ${
                  section === 'start_calling'
                    ? 'border-blue-600 text-blue-600'
                    : 'border-transparent text-slate-600 hover:text-slate-900'
                }`}
              >
                <Sparkles className="w-4 h-4" /> AI Call Setup
              </button>
            )}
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
        </div>
      </div>

      {section === 'campaigns' && canViewCampaigns && <OutboundCampaignsDashboard />}
      {section === 'start_calling' && (
        <StartAiCallingFlow
          key={`start-calling-${syncTick}`}
          onViewResults={() => {
            setSection('call_logs');
          }}
        />
      )}
      {section === 'call_logs' && <VoiceCallLogsView key={`call-logs-${syncTick}`} />}
    </div>
  );
}
