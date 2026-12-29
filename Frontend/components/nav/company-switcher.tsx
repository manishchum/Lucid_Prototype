'use client'

import { Check, ChevronsUpDown } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useTenant } from "@/contexts/tenant-context";
import { cn } from "@/lib/utils";
import { FOCUS_RING } from "./nav-styles";

const NAME_CLS = "line-clamp-2 break-words text-[18px] font-bold leading-snug tracking-tight text-slate-800";

/** Developer-mode company switching, read from the tenant context. */
export function useCompanySwitcher() {
  const { activeCompanyId, availableCompanies, isDeveloperMode, setActiveCompanyId } = useTenant();
  return {
    canSwitch: isDeveloperMode && availableCompanies.length > 0,
    companies: availableCompanies,
    activeId: activeCompanyId,
    select: setActiveCompanyId,
  };
}

/**
 * The company name in the sidebar header. Developers get a "Viewing company" switcher;
 * everyone else sees the plain name (up to two lines, never truncated to one).
 */
export function CompanySwitcher({ companyName }: { companyName: string }) {
  const { canSwitch, companies, activeId, select } = useCompanySwitcher();

  if (!canSwitch) {
    return <p className={NAME_CLS}>{companyName}</p>;
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label="Switch company"
          className={cn("-mx-2 flex w-[calc(100%+1rem)] items-start gap-2 rounded-[12px] px-2 py-1.5 text-left transition-colors hover:bg-zinc-100", FOCUS_RING)}
        >
          <span className="min-w-0 flex-1">
            <span className={cn(NAME_CLS, "block")}>{companyName}</span>
            <span className="mt-0.5 block text-[12px] font-medium leading-none text-slate-400">Viewing company</span>
          </span>
          <ChevronsUpDown className="mt-1 size-4 shrink-0 text-slate-400" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" side="bottom" sideOffset={6} className="z-[70] max-h-[min(420px,var(--radix-dropdown-menu-content-available-height))] w-64 overflow-y-auto overscroll-contain rounded-[14px] p-1.5">
        <DropdownMenuLabel className="px-2 py-1.5 text-[12px] font-medium text-slate-500">Switch company</DropdownMenuLabel>
        {companies.map((company) => (
          <DropdownMenuItem
            key={company.company_id}
            onSelect={() => select(company.company_id)}
            className="gap-2 rounded-[8px] px-2 py-2 text-[14px] font-medium focus:bg-lucid-soft focus:text-lucid"
          >
            <span className="min-w-0 flex-1 truncate">{company.name || company.company_id}</span>
            {company.company_id === activeId && <Check className="size-4 shrink-0 text-lucid" />}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
