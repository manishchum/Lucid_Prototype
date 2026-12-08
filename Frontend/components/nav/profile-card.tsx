'use client'

import { ChevronsUpDown, LogOut } from "lucide-react";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { cn } from "@/lib/utils";
import { FOCUS_RING, RAIL_HIDDEN } from "./nav-styles";
import { ProfileAvatar as Avatar, ProfileCover } from "./profile-visuals";
import { resolveAvatarColor } from "@/lib/avatars";

type ProfileCardProps = {
  name: string;
  email: string;
  userId?: string | null;
  avatarUrl?: string | null;
  roleLabel: string;
  company: string;
  team?: string | null;
  onOpenProfile: () => void;
  onLogout: () => void;
};

/**
 * Profile card pinned to the bottom of the sidebar.
 * The row shows who you are; hovering it opens a mini profile card whose only action is Log out.
 */
export function ProfileCard({ name, email, userId, avatarUrl, roleLabel, company, team, onOpenProfile, onLogout }: ProfileCardProps) {
  // Role is already on the row, so the card shows where the person works.
  const cells = [{ label: 'Company', value: company }, ...(team ? [{ label: 'Team', value: team }] : [])];

  return (
    <HoverCard openDelay={80} closeDelay={140}>
      <HoverCardTrigger asChild>
        <button
          type="button"
          onClick={onOpenProfile}
          aria-label={`${name}, open your profile`}
          className={cn(
            "flex w-full items-center gap-3 rounded-[14px] p-2 text-left transition-colors hover:bg-zinc-100",
            FOCUS_RING,
            "group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:p-1.5"
          )}
        >
          <Avatar userId={userId} src={avatarUrl} className="size-9" />
          <span className={cn("min-w-0 flex-1", RAIL_HIDDEN)}>
            <span className="block truncate text-[14px] font-semibold leading-tight text-slate-900">{name}</span>
            <span className="mt-0.5 block truncate text-[12.5px] text-slate-500">{roleLabel}</span>
          </span>
          <ChevronsUpDown className={cn("size-4 shrink-0 text-slate-400", RAIL_HIDDEN)} />
        </button>
      </HoverCardTrigger>

      <HoverCardContent
        side="right"
        align="end"
        sideOffset={16}
        className="z-[70] w-[300px] rounded-[26px] border-0 bg-white p-1.5 shadow-[0_28px_64px_-16px_rgba(30,41,59,0.32),0_4px_16px_rgba(30,41,59,0.08)] ring-1 ring-slate-900/5"
      >
        <ProfileCover className="h-[96px] rounded-[20px]" color={resolveAvatarColor(avatarUrl, userId)} />

        <div className="relative px-4 pb-4">
          <span className="relative -mt-8 block w-fit rounded-full bg-white p-1">
            <Avatar userId={userId} src={avatarUrl} className="size-16" />
          </span>
          <p className="mt-3 truncate text-[20px] font-semibold tracking-tight text-slate-900">{name}</p>
          {email && <p className="mt-0.5 truncate text-[13px] text-slate-500">{email}</p>}
        </div>

        <div
          className="grid divide-x divide-slate-100 border-t border-slate-100"
          style={{ gridTemplateColumns: `repeat(${cells.length}, minmax(0, 1fr))` }}
        >
          {cells.map((cell) => (
            <div key={cell.label} className="min-w-0 px-2 py-3 text-center">
              <p className="truncate text-[14px] font-semibold text-slate-900" title={cell.value}>{cell.value}</p>
              <p className="mt-0.5 text-[12px] text-slate-500">{cell.label}</p>
            </div>
          ))}
        </div>

        <button
          type="button"
          onClick={onLogout}
          className="flex h-12 w-full items-center justify-center gap-2 rounded-b-[20px] border-t border-slate-100 bg-slate-50 text-[14px] font-semibold text-red-500 outline-none transition-colors hover:bg-red-50 focus-visible:bg-red-50"
        >
          <LogOut className="size-[18px] stroke-[1.7]" />
          Log out
        </button>
      </HoverCardContent>
    </HoverCard>
  );
}
