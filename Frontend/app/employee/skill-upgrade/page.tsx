'use client';

import { useAuth } from '@/contexts/auth-context';
import { useRouter } from 'next/navigation';
import SkillUpgrade from '@/components/career-journey/SkillUpgrade';
import { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { CheckCircle2, X, Info } from 'lucide-react';
import { LoadingProgress } from '@/components/LoadingProgress';
import { useRealProgress } from '@/hooks/useRealProgress';

const notifStyles = {
  success: { bg: 'rgba(37,99,235,0.95)',  border: 'rgba(59,130,246,0.5)',  icon: <CheckCircle2 size={16} /> },
  error:   { bg: 'rgba(220,38,38,0.95)',   border: 'rgba(239,68,68,0.5)',   icon: <X size={16} /> },
  info:    { bg: 'rgba(99,102,241,0.95)',  border: 'rgba(129,140,248,0.5)', icon: <Info size={16} /> },
};

export default function SkillUpgradePage() {
  const { user, loading: authLoading, employeeData } = useAuth();
  const [isLoading, setIsLoading] = useState(true);
  const router = useRouter();
  const skillStepsCompleted = (!authLoading ? 1 : 0) + (!isLoading ? 1 : 0);
  const { progress: loadingProgress, show: showLoadingProgress } = useRealProgress({
    active: authLoading || isLoading,
    completed: skillStepsCompleted,
    total: 2,
  });

  const [notification, setNotification] = useState<{
    message: string;
    type: 'success' | 'error' | 'info';
  } | null>(null);

  useEffect(() => {
    if (!authLoading) {
      if (!user) {
        router.push("/login");
        return;
      }
      
      const addons = employeeData?.subscription_addons || employeeData?.company?.subscription_addons || [];
      if (!addons.includes('sprintverse')) {
        router.push("/employee/welcome");
        return;
      }
      
      setIsLoading(false);
    }
  }, [authLoading, user, employeeData, router]);

  const handleNotification = (message: string, type: 'success' | 'error' | 'info') => {
    setNotification({ message, type });
    setTimeout(() => setNotification(null), 5000);
  };

  if (showLoadingProgress || isLoading || authLoading) {
    return (
      <LoadingProgress
        label="Loading skill upgrades..."
        progress={loadingProgress}
        className="bg-[#05050a] [&_p]:text-slate-300"
      />
    );
  }

  return (
    <div
      className="min-h-screen pb-6 selection:bg-blue-500/30 text-slate-100"
      style={{ background: '#05050a', fontFamily: "'Space Grotesk', ui-sans-serif, system-ui, sans-serif" }}
    >
      {/* ── Toast Notification ── */}
      <AnimatePresence>
        {notification && (
          <motion.div
            initial={{ opacity: 0, scale: 0.9, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.9, y: 20 }}
            className="fixed bottom-6 right-6 z-50 flex items-center gap-3 px-5 py-3 rounded-2xl font-bold shadow-2xl"
            style={{
              background: notifStyles[notification.type].bg,
              border: `1px solid ${notifStyles[notification.type].border}`,
              backdropFilter: 'blur(16px)',
            }}
          >
            {notifStyles[notification.type].icon}
            <span className="text-sm">{notification.message}</span>
          </motion.div>
        )}
      </AnimatePresence>

      <div className="max-w-5xl mx-auto px-6 py-4">
        <SkillUpgrade onNotification={handleNotification} />
      </div>
    </div>
  );
}