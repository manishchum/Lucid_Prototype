'use client'

import React, { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import EmployeeNavigation from "@/components/employee-navigation";
import Footer from "@/components/Footer";
import { SidebarProvider, SidebarInset } from "@/components/ui/sidebar";
import { NAV_PAGE_PREFIXES } from "@/components/nav/nav-config";
import { SIDEBAR_WIDTH, SIDEBAR_WIDTH_ICON } from "@/components/nav/sidebar-width";
import { useAuth, hasActiveSession } from "@/contexts/auth-context";

interface LayoutWithNavigationProps {
  children: React.ReactNode;
}

const LayoutWithNavigation = ({ children }: LayoutWithNavigationProps) => {
  const pathname = usePathname();
  const router = useRouter();
  const { user, loading: authLoading } = useAuth();
  // The layout owns the open/closed state so it can publish the real width to descendants.
  const [sidebarOpen, setSidebarOpen] = useState(true);

  // Pages that show the navigation (menu pages + learner detail pages). /coach has its own layout below.
  const shouldShowNavigation =
    !!pathname &&
    NAV_PAGE_PREFIXES.some((prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`));

  // Fast session check on protected routes when switching tabs
  useEffect(() => {
    if (!shouldShowNavigation) return;

    const verifyActiveSession = () => {
      if (document.visibilityState === "visible") {
        if (!hasActiveSession() && !user && !authLoading) {
          router.replace('/login');
        }
      }
    };

    verifyActiveSession();

    window.addEventListener('focus', verifyActiveSession);
    document.addEventListener('visibilitychange', verifyActiveSession);
    window.addEventListener('storage', verifyActiveSession);

    return () => {
      window.removeEventListener('focus', verifyActiveSession);
      document.removeEventListener('visibilitychange', verifyActiveSession);
      window.removeEventListener('storage', verifyActiveSession);
    };
  }, [shouldShowNavigation, user, authLoading, router]);

  const isCoachPage = !!pathname?.startsWith('/coach');
  const showFooter = !pathname?.startsWith('/admin/voice-agents');

  // --sidebar-width is read by fixed side panels and sticky bars inside the provider
  const providerStyle = {
    '--sidebar-width': sidebarOpen ? SIDEBAR_WIDTH : SIDEBAR_WIDTH_ICON,
    '--sidebar-width-icon': SIDEBAR_WIDTH_ICON,
  } as React.CSSProperties;

  if (isCoachPage) {
    return (
      <SidebarProvider
        open={sidebarOpen}
        onOpenChange={setSidebarOpen}
        style={providerStyle}
        className="h-screen min-h-0 w-full overflow-hidden"
      >
        <EmployeeNavigation />
        <SidebarInset className="h-screen min-h-0 min-w-0 overflow-hidden bg-transparent">
          {children}
        </SidebarInset>
      </SidebarProvider>
    );
  }

  if (!shouldShowNavigation) {
    if (pathname === '/' || pathname === '/login') {
      return <>{children}</>;
    }
    return (
      <div className="flex flex-col min-h-screen">
        <div className="flex-1">
          {children}
        </div>
        {showFooter && <Footer />}
      </div>
    );
  }

  return (
    <SidebarProvider open={sidebarOpen} onOpenChange={setSidebarOpen} style={providerStyle}>
      <EmployeeNavigation />
      <SidebarInset className="min-w-0 bg-transparent">
        <div className="flex-1">
          {children}
        </div>
        {showFooter && <Footer />}
      </SidebarInset>
    </SidebarProvider>
  );
};

export default LayoutWithNavigation;
