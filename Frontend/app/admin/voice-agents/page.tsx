"use client";

import dynamic from 'next/dynamic';
import { notFound } from 'next/navigation';
import { LoadingProgress } from '@/components/LoadingProgress';
import { useAuth } from '@/contexts/auth-context';
import { FEATURES, useTenant } from '@/contexts/tenant-context';

const VoiceAgentsApp = dynamic(() => import('@/components/voice-agents/VoiceAgentsApp'), {
  ssr: false,
  loading: () => (
    <div className="flex-1 flex items-center justify-center h-[calc(100vh-4rem)] bg-slate-50/50">
      <LoadingProgress label="Loading Outbound Campaigns..." size={130} fullScreen={false} />
    </div>
  ),
});

export default function VoiceAgentsPage() {
  const { loading: authLoading, isDeveloper, isSuperAdmin, isAdmin, isManager, isManagerofUsers } = useAuth();
  const { loadingCompanies, hasFeature } = useTenant();

  if (authLoading || loadingCompanies) {
    return (
      <div className="flex-1 flex items-center justify-center h-[calc(100vh-4rem)] bg-slate-50/50">
        <LoadingProgress label="Loading Outbound Campaigns..." size={130} fullScreen={false} />
      </div>
    );
  }

  const isPlatformAdmin = isDeveloper || isSuperAdmin;
  const hasRoleAccess = isPlatformAdmin || isAdmin || isManager || isManagerofUsers;
  const hasVoiceAgentAccess = isPlatformAdmin || hasFeature(FEATURES.VOICE_AGENT);

  if (!hasRoleAccess || !hasVoiceAgentAccess) {
    notFound();
  }

  return <VoiceAgentsApp />;
}
