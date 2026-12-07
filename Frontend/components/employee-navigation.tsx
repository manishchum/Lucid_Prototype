'use client'

import { useState, useEffect } from "react";
import { useRouter, usePathname } from "next/navigation";
import { ChevronRight, PanelLeft, Menu, LayoutGrid, Bell, LogOut } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarSeparator,
  useSidebar,
} from "@/components/ui/sidebar";
import { useAuth } from "@/contexts/auth-context";
import { useTenant } from "@/contexts/tenant-context";
import { useNotifications } from "@/contexts/notification-context";
import { cn } from "@/lib/utils";
import { BrandMark } from "@/components/nav/brand-mark";
import { CompanySwitcher } from "@/components/nav/company-switcher";
import { NavGroup } from "@/components/nav/nav-group";
import { NavRow } from "@/components/nav/nav-row";
import { ProfileCard } from "@/components/nav/profile-card";
import { FOCUS_RING, RAIL_HIDDEN } from "@/components/nav/nav-styles";
import { useNavAccess } from "@/components/nav/use-nav-access";
import {
  ACCOUNT_HREF,
  HOME_HREF,
  isItemActive,
  learnerGroups,
  managerGroups,
  resolveEntries,
  type NavEntry,
} from "@/components/nav/nav-config";

const SIDEBAR_CLS = "z-50 border-slate-100 [&_[data-sidebar=sidebar]]:bg-white";

/**
 * The app sidebar. Menu content lives in components/nav/nav-config.ts; this file only
 * lays out the header, the two menu blocks and the account footer.
 */
const EmployeeNavigation = () => {
  const router = useRouter();
  const pathname = usePathname();
  const { user: authUser, logout, employeeData, loading, rolesLoaded } = useAuth();
  const { activeCompany } = useTenant();
  const access = useNavAccess();
  const { unreadCount, setIsDrawerOpen } = useNotifications();
  const { state, isMobile, setOpen, toggleSidebar, setOpenMobile } = useSidebar();

  const [isNavigating, setIsNavigating] = useState(false);
  const [showReportToast, setShowReportToast] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [groupOpen, setGroupOpen] = useState<Record<string, boolean>>({});

  const isIconMode = state === 'collapsed' && !isMobile;

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    setIsNavigating(false);
  }, [pathname]);

  // One-shot toast flag set when an assessment/quiz result is shown
  useEffect(() => {
    try {
      if (sessionStorage.getItem('show_report_toast') === '1') {
        setShowReportToast(true);
        sessionStorage.removeItem('show_report_toast');
        const t = setTimeout(() => setShowReportToast(false), 6000);
        return () => clearTimeout(t);
      }
    } catch (e) {
      // ignore (SSR or privacy)
    }
  }, [pathname]);

  const displayUser = employeeData || authUser;
  const companyName: string = activeCompany?.name || displayUser?.company_name || 'Company';
  const userName: string = displayUser?.name || 'User';
  const initials = displayUser?.name ? displayUser.name.split(' ').map((n: any) => n[0]).join('').slice(0, 2).toUpperCase() : 'U';
  const teamRaw = (employeeData as any)?.department ?? (employeeData as any)?.team_name ?? (employeeData as any)?.team;
  const teamLabel = typeof teamRaw === 'string' && teamRaw.trim() ? teamRaw.trim() : null;

  const handleNavigate = (href: string) => {
    if (href !== pathname) setIsNavigating(true);
    setOpenMobile(false);
    router.push(href);
  };

  const handleLogout = async () => {
    await logout();
    router.push("/");
  };

  const expandGroup = (key: string) => {
    setGroupOpen((prev) => ({ ...prev, [key]: true }));
    setOpen(true);
  };

  const renderEntry = (entry: NavEntry) =>
    entry.kind === 'group' ? (
      <NavGroup
        key={entry.group.key}
        group={entry.group}
        pathname={pathname}
        openState={groupOpen}
        onOpenChange={(key, open) => setGroupOpen((prev) => ({ ...prev, [key]: open }))}
        iconMode={isIconMode}
        onRailSelect={() => expandGroup(entry.group.key)}
        onNavigate={handleNavigate}
      />
    ) : (
      <NavRow
        key={entry.key}
        label={entry.item.label}
        icon={entry.icon}
        title={entry.title}
        active={isItemActive(entry.item, pathname)}
        onSelect={() => handleNavigate(entry.item.href)}
      />
    );

  const learnerEntries = resolveEntries(learnerGroups, access);
  const managerEntries = access.canAccessConsole ? resolveEntries(managerGroups, access) : [];

  // Keep the layout gap stable while auth/roles load
  if (!mounted || loading || !rolesLoaded) {
    return <Sidebar collapsible="icon" className={SIDEBAR_CLS} />;
  }

  return (
    <>
      {/* Loading overlay while a page change is in flight */}
      {isNavigating && (
        <div className="fixed inset-0 bg-white/60 backdrop-blur-sm z-[100] flex items-center justify-center">
          <div className="flex flex-col items-center gap-3">
            <div className="w-10 h-10 border-4 border-lucid/20 border-t-lucid rounded-full animate-spin"></div>
            <p className="text-sm font-bold text-slate-800">Loading...</p>
          </div>
        </div>
      )}

      {/* Mobile menu toggle (opens the sidebar as a drawer) */}
      <div className="md:hidden fixed top-4 left-4 z-40">
        <Button variant="outline" size="sm" onClick={() => setOpenMobile(true)} className="bg-white shadow-md border-slate-200 w-10 h-10 p-0 rounded-[8px]">
          <Menu size={20} />
        </Button>
      </div>

      {/* One-shot toast beside the sidebar after an assessment/quiz result */}
      {showReportToast && !isMobile && !isIconMode && (
        <div className="fixed bottom-40 z-[60]" style={{ left: 'calc(var(--sidebar-width, 17.5rem) + 0.75rem)' }}>
          <div
            className="flex items-center gap-3 bg-[#111827] text-white text-sm font-medium px-3 py-2 rounded-[8px] shadow-lg cursor-pointer select-none"
            onClick={() => { setShowReportToast(false); handleNavigate('/employee/score-history'); }}
          >
            <span>Click for detailed report</span>
            <ChevronRight size={16} className="opacity-70" />
          </div>
        </div>
      )}

      <Sidebar collapsible="icon" className={SIDEBAR_CLS}>
        {/* Header: logo + panel toggle on top, company name below on its own row.
            In the icon rail the logo itself becomes the expand button on hover. */}
        <SidebarHeader className="gap-0 p-0">
          <div className="flex items-center justify-between px-5 pb-3 pt-6 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:px-0 group-data-[collapsible=icon]:pb-4">
            {/* Expanded: logo goes to the dashboard */}
            <button
              type="button"
              onClick={() => handleNavigate(HOME_HREF)}
              aria-label={`${companyName} dashboard`}
              className={cn("rounded-[10px]", FOCUS_RING, RAIL_HIDDEN)}
            >
              <BrandMark logoUrl={activeCompany?.company_logo} name={companyName} />
            </button>

            {/* Rail: logo swaps to the panel icon on hover and expands the sidebar */}
            <button
              type="button"
              onClick={toggleSidebar}
              aria-label="Expand sidebar"
              title="Expand sidebar"
              className={cn(
                "group/brand relative hidden size-11 place-items-center rounded-xl transition-colors hover:bg-zinc-100 focus-visible:bg-zinc-100",
                FOCUS_RING,
                "group-data-[collapsible=icon]:grid"
              )}
            >
              <span className="transition-opacity duration-150 group-hover/brand:opacity-0 group-focus-visible/brand:opacity-0">
                <BrandMark logoUrl={activeCompany?.company_logo} name={companyName} />
              </span>
              <PanelLeft className="absolute size-5 stroke-[1.6] text-slate-700 opacity-0 transition-opacity duration-150 group-hover/brand:opacity-100 group-focus-visible/brand:opacity-100" />
            </button>

            {/* Desktop: collapse to the icon rail. Mobile drawer: close the menu (toggleSidebar handles both). */}
            <button
              type="button"
              onClick={toggleSidebar}
              aria-label={isMobile ? 'Close menu' : 'Collapse sidebar'}
              title={isMobile ? 'Close menu' : 'Collapse sidebar'}
              className={cn(
                "grid size-8 shrink-0 place-items-center rounded-lg text-slate-500 transition-colors hover:bg-zinc-100 hover:text-slate-900",
                FOCUS_RING,
                RAIL_HIDDEN
              )}
            >
              <PanelLeft className="size-5 stroke-[1.6]" />
            </button>
          </div>

          {/* Company name: full width, up to two lines. Developers can switch company here. */}
          <div className={cn("px-5 pb-4", RAIL_HIDDEN)}>
            <CompanySwitcher companyName={companyName} />
          </div>
        </SidebarHeader>

        <SidebarContent className="custom-scrollbar gap-0 px-3 pt-1 group-data-[collapsible=icon]:px-[17.5px]">
          <SidebarMenu className="gap-0.5">
            <NavRow label="Dashboard" icon={LayoutGrid} active={pathname === HOME_HREF} onSelect={() => handleNavigate(HOME_HREF)} />
            {learnerEntries.map(renderEntry)}
          </SidebarMenu>

          {/* Manage block (managers and above) */}
          {managerEntries.length > 0 && (
            <>
              {isIconMode ? (
                <div className="mx-3 my-3 border-t border-slate-200" />
              ) : (
                <p className="px-3 pb-1 pt-5 text-[12px] font-medium text-slate-400 select-none">Manage</p>
              )}
              <SidebarMenu className="gap-0.5">{managerEntries.map(renderEntry)}</SidebarMenu>
            </>
          )}
        </SidebarContent>

        {/* Account: notifications, then the profile card. Logout lives in the card's hover. */}
        <SidebarFooter className="gap-0 px-3 pb-3 pt-0 group-data-[collapsible=icon]:px-[17.5px]">
          <SidebarSeparator className="mx-0 mb-2" />
          <SidebarMenu className="gap-0.5">
            <NavRow label="Notifications" icon={Bell} badge={unreadCount} onSelect={() => setIsDrawerOpen(true)} />
            {/* Touch devices have no hover, so keep an explicit Log out row in the drawer */}
            {isMobile && (
              <NavRow
                label="Log out"
                icon={LogOut}
                onSelect={handleLogout}
                className="text-red-500 hover:bg-red-50 hover:text-red-500 [&>svg]:!text-red-500 [&:hover>svg]:!text-red-500"
              />
            )}
          </SidebarMenu>
          <SidebarSeparator className="mx-0 my-2" />
          <ProfileCard
            name={userName}
            email={displayUser?.email || ''}
            initials={initials}
            roleLabel={access.roleLabel}
            company={companyName}
            team={teamLabel}
            onOpenProfile={() => handleNavigate(ACCOUNT_HREF)}
            onLogout={handleLogout}
          />
        </SidebarFooter>
      </Sidebar>
    </>
  );
};

export default EmployeeNavigation;
