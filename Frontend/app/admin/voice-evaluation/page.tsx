'use client';

import dynamic from 'next/dynamic';
import { notFound } from 'next/navigation';
import { LoadingProgress } from '@/components/LoadingProgress';
import { useAuth } from '@/contexts/auth-context';

const VoiceEvaluationApp = dynamic(
  () => import('@/components/voice-evaluation/VoiceEvaluationApp'),
  {
    ssr: false,
    loading: () => (
      <div className="flex-1 flex items-center justify-center h-[calc(100vh-4rem)] bg-slate-50/50">
        <LoadingProgress label="Loading Voice Agent Evaluations..." size={130} fullScreen={false} />
      </div>
    ),
  }
);

export default function VoiceEvaluationPage() {
  const { loading, isDeveloper } = useAuth();

  if (loading) {
    return (
      <div className="flex-1 flex items-center justify-center h-[calc(100vh-4rem)] bg-slate-50/50">
        <LoadingProgress label="Loading Voice Agent Evaluations..." size={130} fullScreen={false} />
      </div>
    );
  }

  if (!isDeveloper) {
    notFound();
  }

  return <VoiceEvaluationApp />;
}
