"use client";

import dynamic from 'next/dynamic';
import { LoadingProgress } from '@/components/LoadingProgress';

const VoiceAgentsApp = dynamic(() => import('@/components/voice-agents/VoiceAgentsApp'), {
  ssr: false,
  loading: () => (
    <div className="flex-1 flex items-center justify-center h-[calc(100vh-4rem)] bg-slate-50/50">
      <LoadingProgress label="Loading Voice Agents Studio..." size={130} fullScreen={false} />
    </div>
  ),
});

export default function VoiceAgentsPage() {
  return <VoiceAgentsApp />;
}
