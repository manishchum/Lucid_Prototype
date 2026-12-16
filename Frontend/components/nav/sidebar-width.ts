'use client'

import { useSidebar } from "@/components/ui/sidebar";

/** Width of the expanded sidebar and of the collapsed icon rail. Single source of truth. */
export const SIDEBAR_WIDTH = '17.5rem';
export const SIDEBAR_WIDTH_ICON = '5rem';

/**
 * Current sidebar width, for fixed/sticky elements that must start after the nav.
 * Must be used inside the SidebarProvider (every page that shows the nav is).
 */
export function useSidebarWidth(): string {
  const { state } = useSidebar();
  return state === 'collapsed' ? SIDEBAR_WIDTH_ICON : SIDEBAR_WIDTH;
}
