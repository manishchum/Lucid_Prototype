'use client'

import type { LucideIcon } from "lucide-react";
import { SidebarMenuButton, SidebarMenuItem } from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";
import { navRowVariants, RAIL_HIDDEN } from "./nav-styles";

type NavRowProps = {
  label: string;
  icon: LucideIcon;
  /** `top`: a row in the main list. `sub`: a page under a group (tree connector on the left). */
  level?: 'top' | 'sub';
  active?: boolean;
  onSelect: () => void;
  /** Unread-style count shown on the right (and as a dot in the icon rail). */
  badge?: number;
  title?: string;
  /** Sub rows only: the last row ends the connector line. */
  isLast?: boolean;
  className?: string;
};

/** The tree connector drawn to the left of a sub row: a rounded elbow, plus the line down to the next sibling. */
export function TreeConnector({ isLast }: { isLast: boolean }) {
  return (
    <>
      <span aria-hidden className="pointer-events-none absolute -left-[9px] top-0 h-[18px] w-[9px] rounded-bl-[8px] border-b border-l border-slate-200" />
      {!isLast && <span aria-hidden className="pointer-events-none absolute -bottom-0.5 -left-[9px] top-[18px] border-l border-slate-200" />}
    </>
  );
}

/** The single row used everywhere in the sidebar (links, actions, flattened groups, pages under a group). */
export function NavRow({ label, icon: Icon, level = 'top', active = false, onSelect, badge, title, isLast = false, className }: NavRowProps) {
  const isSub = level === 'sub';

  return (
    <SidebarMenuItem className={isSub ? 'ml-[9px]' : undefined}>
      {isSub && <TreeConnector isLast={isLast} />}

      <SidebarMenuButton
        isActive={active}
        tooltip={isSub ? undefined : label}
        title={title}
        onClick={onSelect}
        className={cn(navRowVariants({ level }), className)}
      >
        {/* Empty slot keeps top-level icons aligned with group rows (which hold a triangle here) */}
        {!isSub && <span aria-hidden className={cn("w-3.5 shrink-0", RAIL_HIDDEN)} />}
        <Icon />
        <span className={cn("truncate", !isSub && RAIL_HIDDEN)}>{label}</span>
      </SidebarMenuButton>

      {!!badge && badge > 0 && (
        <>
          <span className={cn("pointer-events-none absolute right-2.5 top-1/2 grid h-6 min-w-6 -translate-y-1/2 place-items-center rounded-md bg-lucid-softer px-1.5 text-[12px] font-bold text-lucid", RAIL_HIDDEN)}>
            {badge > 99 ? '99+' : badge}
          </span>
          <span className="pointer-events-none absolute right-2 top-2 hidden size-2.5 rounded-full bg-lucid ring-2 ring-white group-data-[collapsible=icon]:block" />
        </>
      )}
    </SidebarMenuItem>
  );
}
