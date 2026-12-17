"use client";

import React from 'react';
import {
  ArrowLeft,
  Bot,
  CheckCircle2,
  Clock,
  Phone,
  User,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  type PracticeCallStartResponse,
  type VoiceScenarioRecord,
} from '@/lib/voice/experience-api';

interface VoiceAgentActiveCallProps {
  scenario: VoiceScenarioRecord;
  campaignId: string;
  startResponse: PracticeCallStartResponse;
  dialedPhone?: string | null;
  userName?: string | null;
  userId?: string | null;
  micStream?: MediaStream | null;
  initialMicMuted?: boolean;
  onExit: () => void;
}

export const VoiceAgentActiveCall: React.FC<VoiceAgentActiveCallProps> = ({
  scenario,
  campaignId,
  startResponse,
  dialedPhone,
  userName,
  userId,
  onExit,
}) => {
  const displayPhone = dialedPhone || startResponse.masked_phone;
  const userIdentifier = startResponse.user_results?.[0]?.user_identifier || userId || null;
  const displayUser = userName
    ? userIdentifier
      ? `${userName} (${userIdentifier})`
      : userName
    : userIdentifier || 'Authenticated User';

  return (
    <div className="min-h-screen bg-slate-50/60 py-8 sm:py-12">
      <div className="container mx-auto px-4 max-w-3xl space-y-6">
        <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-6 sm:p-8 space-y-6">
          {/* Top Status */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
              <span>Call Dispatched</span>
            </div>
            <div className="inline-flex items-center gap-2 text-xs font-mono text-slate-600 bg-slate-100 px-3 py-1 rounded-full">
              <Clock className="w-3.5 h-3.5" />
              <span>{new Date(startResponse.started_at).toLocaleTimeString()}</span>
            </div>
          </div>

          {/* Agent Avatar & Scenario Title */}
          <div className="text-center py-4 space-y-3">
            <div className="mx-auto w-20 h-20 rounded-2xl bg-gradient-to-br from-purple-600 to-indigo-600 text-white flex items-center justify-center shadow-lg shadow-purple-500/20 relative">
              <Bot className="w-10 h-10" />
              <span className="absolute -top-1 -right-1 w-3.5 h-3.5 rounded-full bg-emerald-400 border-2 border-white" />
            </div>
            <div>
              <h1 className="text-xl sm:text-2xl font-bold text-slate-900">
                {startResponse.agent_name || scenario.agent_name || 'AI Voice Agent'}
              </h1>
              <p className="text-sm text-slate-500 mt-0.5">{scenario.title}</p>
            </div>
            <p className="text-xs text-slate-600 max-w-md mx-auto">
              {startResponse.message ||
                'Your call has been dispatched to your phone. Please answer the incoming call.'}
            </p>
          </div>

          {/* Dispatched Call Details */}
          <div className="rounded-xl bg-slate-50 border border-slate-200/80 p-4 space-y-3 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-slate-700">
              <div className="flex items-start gap-2">
                <Phone className="w-4 h-4 text-purple-600 mt-0.5 shrink-0" />
                <div>
                  <div className="text-slate-500">Calling Number</div>
                  <div className="font-semibold text-slate-900 font-mono">{displayPhone}</div>
                </div>
              </div>
              <div className="flex items-start gap-2">
                <User className="w-4 h-4 text-indigo-600 mt-0.5 shrink-0" />
                <div>
                  <div className="text-slate-500">User</div>
                  <div className="font-semibold text-slate-900 break-all">{displayUser}</div>
                </div>
              </div>
              <div>
                <span className="text-slate-500">Campaign: </span>
                <span className="font-medium text-slate-800">{startResponse.campaign_id || campaignId}</span>
              </div>
              <div>
                <span className="text-slate-500">Status: </span>
                <span className="font-medium capitalize text-emerald-700">{startResponse.status || 'queued'}</span>
              </div>
              {startResponse.cohort_id && (
                <div className="sm:col-span-2">
                  <span className="text-slate-500">Cohort ID: </span>
                  <span className="font-mono text-slate-800">{startResponse.cohort_id}</span>
                </div>
              )}
            </div>
          </div>

          {/* Back to Campaign */}
          <div className="flex justify-center pt-2">
            <Button
              type="button"
              onClick={onExit}
              className="rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-700 hover:to-indigo-700 text-white gap-2 px-6"
            >
              <ArrowLeft className="w-4 h-4" />
              Back to Campaign
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
};
