import {
  BarChart3, Users, Upload, Building2, CheckCircle2, ListChecks, TrendingUp, Zap, UsersRound,
  Briefcase, Award, Sparkles, Headset, Send, AudioLines, Mic, Folder, Database, FileText, ShieldCheck,
  Settings as SettingsIcon,
  type LucideIcon,
} from "lucide-react";
import { FEATURES } from "@/contexts/tenant-context";
import type { NavContext } from "./use-nav-access";

// ---------------------------------------------------------------------
// Sidebar menu: plain rows for everyone, then Console and KPI groups for managers and above.
// This file is data only. Add, rename or move a page here; the sidebar renders it.
// A group with more than one visible page is collapsible; with exactly one it
// flattens into a direct row (see resolveEntries).
// ---------------------------------------------------------------------

export const HOME_HREF = '/employee/welcome';
export const ACCOUNT_HREF = '/employee/account';
export const MANAGE_HOME_HREF = '/admin/dashboard/analytics';
export const COACH_HREF = '/coach';

/** A page. */
export type NavItem = {
  key: string;
  label: string;
  icon: LucideIcon;
  href: string;
  /** Hide the item unless this returns true. Omit to always show. */
  visibleWhen?: (ctx: NavContext) => boolean;
};

/** A second-level group inside a group (e.g. Measure > KPI > pages). */
export type NavParent = {
  key: string;
  label: string;
  icon: LucideIcon;
  children: NavItem[];
  visibleWhen?: (ctx: NavContext) => boolean;
};

export type NavNode = NavItem | NavParent;

export type NavGroup = {
  key: string;
  title: string;
  icon: LucideIcon;
  hint: string;
  items: NavNode[];
};

export const isParent = (node: NavNode): node is NavParent => 'children' in node;

// ---- Menu -----------------------------------------------------------------
/** A single page shown as a plain top-level row (no group around it). */
const row = (item: NavItem): NavGroup => ({ key: item.key, title: item.label, icon: item.icon, hint: '', items: [item] });

/** Rows for everyone, in order. */
export const learnerGroups: NavGroup[] = [
  row({ key: 'arena', label: 'Arena', icon: Zap, href: '/employee/gamified-arena', visibleWhen: (c) => c.hasFeature(FEATURES.GAMIFICATION) }),
  row({ key: 'reports', label: 'Reports', icon: FileText, href: '/employee/score-history', visibleWhen: (c) => c.hasFeature(FEATURES.REPORTS) }),
  row({ key: 'library', label: 'Content Library', icon: Folder, href: '/admin/content-library' }),
  row({ key: 'sprint-verse', label: 'SprintVerse', icon: Award, href: '/employee/skill-upgrade', visibleWhen: (c) => c.hasFeature(FEATURES.SPRINTVERSE) }),
  row({ key: 'roleplay', label: 'Role-Play', icon: Headset, href: '/employee/roleplay', visibleWhen: (c) => c.hasFeature(FEATURES.ROLE_PLAY) }),
  row({ key: 'voice-notes', label: 'Voice Notes', icon: Mic, href: '/employee/voice-notes', visibleWhen: (c) => c.hasFeature(FEATURES.VOICE_AGENT) }),
  row({ key: 'coach', label: 'AI Coach', icon: Sparkles, href: COACH_HREF, visibleWhen: (c) => c.hasFeature(FEATURES.AI_COACH) }),
];

/** Console and KPI: collapsible groups (managers and above). */
export const managerGroups: NavGroup[] = [
  {
    key: 'console',
    title: 'Console',
    icon: ShieldCheck,
    hint: 'Manage your platform',
    items: [
      { key: 'analytics', label: 'Analytics', icon: BarChart3, href: MANAGE_HOME_HREF },
      { key: 'company-access', label: 'Company Access', icon: Building2, href: '/admin/dashboard/company-access', visibleWhen: (c) => c.isDeveloper },
      { key: 'content-insights', label: 'Content Insights', icon: BarChart3, href: '/developer/insights', visibleWhen: (c) => c.isDeveloper },
      { key: 'tasks', label: 'Task Management', icon: ListChecks, href: '/task-manager', visibleWhen: (c) => c.hasFeature(FEATURES.TASK_MANAGEMENT) },
      { key: 'assignments', label: 'Assign Sprints', icon: Users, href: '/admin/dashboard/employees', visibleWhen: (c) => c.isAdminTier },
      { key: 'sprint-manager', label: 'Sprint Manager', icon: Upload, href: '/admin/dashboard/uploads', visibleWhen: (c) => c.isAdminTier },
      { key: 'voice-agents', label: 'Voice Agent Studio', icon: AudioLines, href: '/admin/voice-agents', visibleWhen: (c) => c.isDeveloper || ((c.isAdminTier || c.isManagerOnly) && c.hasFeature(FEATURES.VOICE_AGENT)) },
      { key: 'voice-evaluation', label: 'Voice Evaluation', icon: ShieldCheck, href: '/admin/voice-evaluation', visibleWhen: (c) => c.isDeveloper },
      { key: 'data-points', label: 'Coach Ingestion', icon: Database, href: '/admin/coach-uploads', visibleWhen: (c) => c.isAdminTier && c.hasFeature(FEATURES.AI_COACH) },
      { key: 'review-queue', label: 'Expert in the Loop', icon: CheckCircle2, href: '/admin/dashboard/human-in-the-loop', visibleWhen: (c) => c.isAdminTier },
      { key: 'path-builder', label: '+SprintVerse', icon: Briefcase, href: '/admin/career-journeys', visibleWhen: (c) => c.isAdminTier },
      { key: 'dispatch', label: 'Dispatch Center', icon: Send, href: '/admin/dashboard/dispatch-center', visibleWhen: (c) => c.isAdminTier },
    ],
  },
  {
    key: 'kpi',
    title: 'KPI',
    icon: TrendingUp,
    hint: 'Measure impact',
    items: [
      { key: 'kpi-intelligence', label: 'KPI Intelligence', icon: TrendingUp, href: '/kpi/intelligence', visibleWhen: (c) => c.showKpi },
      { key: 'kpi-configuration', label: 'KPI Configuration', icon: SettingsIcon, href: '/kpi/configuration', visibleWhen: (c) => c.showKpi },
      { key: 'kpi-turbo', label: 'KPI TurboCharge', icon: Zap, href: '/kpi/turbocharge', visibleWhen: (c) => c.showKpi },
      { key: 'workforce', label: 'Workforce Overview', icon: UsersRound, href: '/kpi/workforce-overview', visibleWhen: (c) => c.showKpi },
    ],
  },
];

// ---- Rendering helpers --------------------------------------------------

/** A group with several pages stays a collapsible group; a single page becomes a direct link. */
export type NavEntry =
  | { kind: 'group'; group: NavGroup }
  | { kind: 'link'; key: string; item: NavItem; icon: LucideIcon; title: string };

/** Drop what the user may not see: hidden pages, and second-level groups left with no pages. */
function visibleNodes(nodes: NavNode[], ctx: NavContext): NavNode[] {
  const result: NavNode[] = [];
  for (const node of nodes) {
    if (!(node.visibleWhen?.(ctx) ?? true)) continue;
    if (isParent(node)) {
      const children = node.children.filter((child) => child.visibleWhen?.(ctx) ?? true);
      if (children.length > 0) result.push({ ...node, children });
    } else {
      result.push(node);
    }
  }
  return result;
}

export function resolveEntries(groups: NavGroup[], ctx: NavContext): NavEntry[] {
  const entries: NavEntry[] = [];
  for (const group of groups) {
    const items = visibleNodes(group.items, ctx);
    if (items.length === 0) continue;
    const only = items[0];
    if (items.length === 1 && !isParent(only)) {
      entries.push({ kind: 'link', key: group.key, item: only, icon: group.icon, title: group.hint ? `${group.title}: ${group.hint}` : group.title });
    } else {
      entries.push({ kind: 'group', group: { ...group, items } });
    }
  }
  return entries;
}

export const isItemActive = (item: NavItem, pathname: string | null): boolean =>
  !!pathname &&
  (pathname === item.href ||
    (item.href === '/employee/voice-agents' && pathname.startsWith('/employee/voice-agents/')));

/** True when the node, or any page inside it, is the current page. */
export const nodeHasActive = (node: NavNode, pathname: string | null): boolean =>
  isParent(node) ? node.children.some((child) => isItemActive(child, pathname)) : isItemActive(node, pathname);

// ---- Routes that render the navigation ------------------------------------
// Every nav page, plus detail pages that belong to the learner flow but are not menu rows.
// /coach is excluded on purpose: it has its own full-height layout.
const DETAIL_PAGE_PREFIXES = ['/employee/training-plan', '/employee/module', '/employee/quiz', '/employee/assessment', '/employee/voice-agents'];

export const NAV_PAGE_PREFIXES: string[] = Array.from(
  new Set([
    HOME_HREF,
    ACCOUNT_HREF,
    ...[...learnerGroups, ...managerGroups].flatMap((g) => g.items.flatMap((node) => (isParent(node) ? node.children : [node]).map((page) => page.href))),
    ...DETAIL_PAGE_PREFIXES,
  ])
).filter((href) => href !== COACH_HREF);
