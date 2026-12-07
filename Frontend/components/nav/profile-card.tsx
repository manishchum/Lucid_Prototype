'use client'

import { ChevronsUpDown, LogOut } from "lucide-react";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { cn } from "@/lib/utils";
import { FOCUS_RING, RAIL_HIDDEN } from "./nav-styles";

// Fine film grain for the card cover
const GRAIN_SVG =
  "<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' stitchTiles='stitch'/>" +
  "<feColorMatrix values='0 0 0 0 .25  0 0 0 0 .35  0 0 0 0 .65  0 0 0 .6 0'/></filter><rect width='100%' height='100%' filter='url(#n)'/></svg>";
const GRAIN = `url("data:image/svg+xml,${encodeURIComponent(GRAIN_SVG)}")`;

const Avatar = ({ initials, className }: { initials: string; className?: string }) => (
  <span className={cn("relative grid shrink-0 place-items-center rounded-full bg-lucid-softer font-bold text-lucid", className)}>
    {initials}
  </span>
);

type ProfileCardProps = {
  name: string;
  email: string;
  initials: string;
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
export function ProfileCard({ name, email, initials, roleLabel, company, team, onOpenProfile, onLogout }: ProfileCardProps) {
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
          <span className="relative shrink-0">
            <Avatar initials={initials} className="size-9 text-[13px]" />
            <span className="absolute -bottom-0.5 -right-0.5 size-2.5 rounded-full border-2 border-white bg-[#4ADE80]" />
          </span>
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
        {/* Cover: a soft sky in Lucid blue, with cloud shapes and fine grain */}
        <div
          className="relative h-[96px] overflow-hidden rounded-[20px]"
          style={{ background: 'linear-gradient(140deg, #CFDCF8 0%, #A9BFF0 52%, #86A1E8 100%)' }}
        >
          <span className="absolute -left-6 top-3 h-14 w-32 rounded-full bg-white/55 blur-xl" />
          <span className="absolute left-16 top-9 h-12 w-36 rounded-full bg-white/45 blur-xl" />
          <span className="absolute -right-8 -top-4 h-16 w-28 rounded-full bg-white/50 blur-xl" />
          <span className="absolute inset-0 opacity-40 mix-blend-multiply" style={{ backgroundImage: GRAIN }} />
        </div>

        <div className="relative px-4 pb-4">
          <span className="relative -mt-8 block w-fit rounded-full bg-white p-1">
            <Avatar initials={initials} className="size-16 text-[22px]" />
            <span className="absolute bottom-1.5 right-1.5 size-3.5 rounded-full border-[3px] border-white bg-[#4ADE80]" />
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
