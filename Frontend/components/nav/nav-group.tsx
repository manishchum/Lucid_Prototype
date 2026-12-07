'use client'

import { ChevronRight, Triangle } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { SidebarMenu, SidebarMenuButton, SidebarMenuItem } from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";
import { isItemActive, isParent, nodeHasActive, type NavGroup as NavGroupData, type NavParent } from "./nav-config";
import { NavRow, TreeConnector } from "./nav-row";
import { navRowVariants } from "./nav-styles";

type NavGroupProps = {
  group: NavGroupData;
  pathname: string | null;
  /**
   * The user's own open/closed choices, keyed by group key (and `group/parent` for second-level groups).
   * A key with no choice yet is open only if it holds the current page.
   */
  openState: Record<string, boolean>;
  onOpenChange: (key: string, open: boolean) => void;
  /** Sidebar is collapsed to the icon rail. */
  iconMode: boolean;
  /** Tapping a group icon in the rail expands the sidebar on that group. */
  onRailSelect: () => void;
  onNavigate: (href: string) => void;
};

/** A collapsible group: triangle, icon, title. Opening it reveals its real pages under a connector line. */
export function NavGroup({ group, pathname, openState, onOpenChange, iconMode, onRailSelect, onNavigate }: NavGroupProps) {
  const GroupIcon = group.icon;
  const hasActive = group.items.some((node) => nodeHasActive(node, pathname));
  const open = openState[group.key] ?? hasActive;

  if (iconMode) {
    return (
      <SidebarMenuItem>
        <SidebarMenuButton isActive={hasActive} tooltip={group.title} onClick={onRailSelect} className={navRowVariants({ level: 'top' })}>
          <GroupIcon />
        </SidebarMenuButton>
      </SidebarMenuItem>
    );
  }

  return (
    <SidebarMenuItem>
      <Collapsible open={open} onOpenChange={(next) => onOpenChange(group.key, next)}>
        <CollapsibleTrigger asChild>
          <SidebarMenuButton
            isActive={hasActive}
            title={group.hint}
            // When open, the page row carries the pill; the group row keeps only the blue text/icon
            className={cn(navRowVariants({ level: 'top' }), open && hasActive && "data-[active=true]:bg-transparent hover:bg-lucid-soft")}
          >
            <span className="grid w-3.5 shrink-0 place-items-center" aria-hidden>
              <Triangle className={cn("!size-2 fill-current stroke-0 !text-slate-500 transition-transform duration-200", open ? "rotate-180" : "rotate-90")} />
            </span>
            <GroupIcon />
            <span className="truncate">{group.title}</span>
          </SidebarMenuButton>
        </CollapsibleTrigger>

        <CollapsibleContent>
          <div className="relative ml-[19px] mt-0.5 pb-1">
            <SidebarMenu className="gap-0.5">
              {group.items.map((node, index) => {
                const isLast = index === group.items.length - 1;
                if (isParent(node)) {
                  const parentKey = `${group.key}/${node.key}`;
                  return (
                    <NavSubGroup
                      key={node.key}
                      node={node}
                      isLast={isLast}
                      pathname={pathname}
                      open={openState[parentKey]}
                      onOpenChange={(next) => onOpenChange(parentKey, next)}
                      onNavigate={onNavigate}
                    />
                  );
                }
                return (
                  <NavRow
                    key={node.key}
                    level="sub"
                    label={node.label}
                    icon={node.icon}
                    active={isItemActive(node, pathname)}
                    isLast={isLast}
                    onSelect={() => onNavigate(node.href)}
                  />
                );
              })}
            </SidebarMenu>
          </div>
        </CollapsibleContent>
      </Collapsible>
    </SidebarMenuItem>
  );
}

type NavSubGroupProps = {
  node: NavParent;
  isLast: boolean;
  pathname: string | null;
  open: boolean | undefined;
  onOpenChange: (open: boolean) => void;
  onNavigate: (href: string) => void;
};

/** A second-level group under a group (Measure > KPI > pages): a sub row that opens its own pages. */
function NavSubGroup({ node, isLast, pathname, open: openChoice, onOpenChange, onNavigate }: NavSubGroupProps) {
  const Icon = node.icon;
  const hasActive = node.children.some((child) => isItemActive(child, pathname));
  const open = openChoice ?? hasActive;

  return (
    <SidebarMenuItem className="ml-[9px]">
      <TreeConnector isLast={isLast} />
      <Collapsible open={open} onOpenChange={onOpenChange}>
        <CollapsibleTrigger asChild>
          <SidebarMenuButton
            isActive={hasActive}
            className={cn(navRowVariants({ level: 'sub' }), open && hasActive && "data-[active=true]:bg-transparent hover:bg-lucid-soft")}
          >
            <Icon />
            <span className="truncate">{node.label}</span>
            {/* In a span so the sub-row's "every direct svg is blue" rule does not recolour it */}
            <span className="ml-auto grid shrink-0 place-items-center text-slate-400" aria-hidden>
              <ChevronRight className={cn("size-3.5 transition-transform duration-200", open && "rotate-90")} />
            </span>
          </SidebarMenuButton>
        </CollapsibleTrigger>

        <CollapsibleContent>
          {/* The connector line sits under this row's icon; pages hang off it */}
          <div className="relative ml-[17px] mt-0.5 pb-1">
            <SidebarMenu className="gap-0.5">
              {node.children.map((child, index) => (
                <NavRow
                  key={child.key}
                  level="sub"
                  label={child.label}
                  icon={child.icon}
                  active={isItemActive(child, pathname)}
                  isLast={index === node.children.length - 1}
                  onSelect={() => onNavigate(child.href)}
                />
              ))}
            </SidebarMenu>
          </div>
        </CollapsibleContent>
      </Collapsible>
    </SidebarMenuItem>
  );
}
