'use client'

import { useAuth } from "@/contexts/auth-context";
import { useTenant, FEATURES } from "@/contexts/tenant-context";

/**
 * Who the signed-in user is and what they may see in the navigation.
 * One place for the role ladder, shared by the sidebar rows and the profile card.
 */
export function useNavAccess() {
  const { isAdmin, isSuperAdmin, isDeveloper, isManager } = useAuth();
  const { hasFeature } = useTenant();

  const canAccessConsole = !!(isAdmin || isSuperAdmin || isDeveloper || isManager);
  const isManagerOnly = !!isManager && !isAdmin && !isSuperAdmin && !isDeveloper;
  const isAdminTier = canAccessConsole && !isManagerOnly; // admin / super admin / developer
  const showKpi = hasFeature(FEATURES.KPI) && !!isSuperAdmin;
  const roleLabel = isDeveloper ? 'Developer' : isSuperAdmin ? 'Super admin' : isAdmin ? 'Admin' : isManager ? 'Manager' : 'Learner';

  return {
    hasFeature,
    isDeveloper: !!isDeveloper,
    canAccessConsole,
    isManagerOnly,
    isAdminTier,
    showKpi,
    roleLabel,
  };
}

/** What a navigation item's `visibleWhen` predicate receives. */
export type NavContext = ReturnType<typeof useNavAccess>;
