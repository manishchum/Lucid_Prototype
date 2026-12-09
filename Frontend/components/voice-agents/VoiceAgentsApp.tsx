"use client";

import React, { useState } from 'react';
import { ListOrdered, PhoneOutgoing } from 'lucide-react';
import { OutboundCampaignsDashboard } from '@/components/voice-agents/OutboundCampaignsDashboard';
import { VoiceCallLogsView } from '@/components/voice-agents/VoiceCallLogsView';

export default function VoiceAgentsApp() {
  const [section, setSection] = useState<'campaigns' | 'call_logs'>('campaigns');

  return (
    <div className="min-h-[calc(100vh-4rem)] bg-slate-50/50 text-slate-900">
      <div className="bg-white border-b border-slate-200">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex items-center gap-6">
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

      {section === 'campaigns' ? (
        <OutboundCampaignsDashboard />
      ) : (
        <VoiceCallLogsView />
      )}
    </div>
  );
}
