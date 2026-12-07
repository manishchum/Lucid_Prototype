import {
  BarChart3, Users, Upload, Building2, CheckCircle2, ListChecks, TrendingUp, Zap, UsersRound,
  Briefcase, Award, Sparkles, Headset, Send, AudioLines, Mic, Folder, Database, BookOpen, Dumbbell,
  Trophy, ChartNoAxesColumnIncreasing, Inbox, Hammer, Truck, Gauge, ShieldCheck, Target, Rocket,
  Settings as SettingsIcon,
  type LucideIcon,
} from "lucide-react";
import { FEATURES } from "@/contexts/tenant-context";
import type { NavContext } from "./use-nav-access";

// ---------------------------------------------------------------------
// Navigation story: Lucid turns a company's own knowledge into rep performance.
//   Learner loop:  Learn -> Practice -> Prove -> Grow
//   Manage block:  Capture -> Build -> Deliver -> Measure   (managers and above)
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

// ---- Learner loop -------------------------------------------------------
export const learnerGroups: NavGroup[] = [
  {
    key: 'learn',
    title: 'Learn',
    icon: BookOpen,
    hint: 'Build knowledge',
    items: [
      { key: 'library', label: 'Knowledge Library', icon: Folder, href: '/admin/content-library' },
    ],
  },
  {
    key: 'practice',
    title: 'Practice',
    icon: Dumbbell,
    hint: 'Rehearse real conversations',
    items: [
      { key: 'roleplay', label: 'Role-Play', icon: Headset, href: '/employee/roleplay', visibleWhen: (c) => c.hasFeature(FEATURES.ROLE_PLAY) },
      { key: 'pitch-lab', label: 'Pitch Lab', icon: Mic, href: '/employee/voice-notes' },
      { key: 'coach', label: 'Yukti · AI Coach', icon: Sparkles, href: COACH_HREF, visibleWhen: (c) => c.hasFeature(FEATURES.AI_COACH) },
    ],
  },
  {
    key: 'prove',
    title: 'Prove',
    icon: Trophy,
    hint: 'See your progress',
    items: [
      { key: 'progress', label: 'My Progress', icon: TrendingUp, href: '/employee/score-history', visibleWhen: (c) => c.hasFeature(FEATURES.REPORTS) },
      { key: 'arena', label: 'Leaderboard', icon: Zap, href: '/employee/gamified-arena', visibleWhen: (c) => c.hasFeature(FEATURES.GAMIFICATION) },
    ],
  },
  {
    key: 'grow',
    title: 'Grow',
    icon: ChartNoAxesColumnIncreasing,
    hint: 'Chart your career',
    items: [
      { key: 'career-paths', label: 'Career Paths', icon: Award, href: '/employee/skill-upgrade', visibleWhen: (c) => c.hasFeature(FEATURES.SPRINTVERSE) },
    ],
  },
];

// ---- Manage block (managers and above) ----------------------------------
export const managerGroups: NavGroup[] = [
  {
    key: 'capture',
    title: 'Capture',
    icon: Inbox,
    hint: 'Bring company knowledge in',
    items: [
      { key: 'data-points', label: 'Data Points', icon: Database, href: '/admin/coach-uploads', visibleWhen: (c) => c.isAdminTier && c.hasFeature(FEATURES.AI_COACH) },
    ],
  },
  {
    key: 'build',
    title: 'Build',
    icon: Hammer,
    hint: 'Turn knowledge into training',
    items: [
      { key: 'sprint-studio', label: 'Sprint Studio', icon: Upload, href: '/admin/dashboard/uploads', visibleWhen: (c) => c.isAdminTier },
      { key: 'path-builder', label: 'Path Builder', icon: Briefcase, href: '/admin/career-journeys', visibleWhen: (c) => c.isAdminTier },
      { key: 'voice-agents', label: 'Voice Agent Studio', icon: AudioLines, href: '/admin/voice-agents', visibleWhen: (c) => c.isAdminTier },
      { key: 'review-queue', label: 'Review Queue', icon: CheckCircle2, href: '/admin/dashboard/human-in-the-loop', visibleWhen: (c) => c.isAdminTier },
    ],
  },
  {
    key: 'deliver',
    title: 'Deliver',
    icon: Truck,
    hint: 'Get it to the right people',
    items: [
      { key: 'assignments', label: 'Assign Sprints', icon: Users, href: '/admin/dashboard/employees', visibleWhen: (c) => c.isAdminTier },
      { key: 'tasks', label: 'Tasks', icon: ListChecks, href: '/task-manager', visibleWhen: (c) => c.hasFeature(FEATURES.TASK_MANAGEMENT) },
      { key: 'dispatch', label: 'Nudges & Delivery', icon: Send, href: '/admin/dashboard/dispatch-center', visibleWhen: (c) => c.isAdminTier },
    ],
  },
  {
    key: 'measure',
    title: 'Measure',
    icon: Gauge,
    hint: 'Prove the impact',
    items: [
      { key: 'team-performance', label: 'Team Performance', icon: BarChart3, href: MANAGE_HOME_HREF },
      {
        key: 'kpi',
        label: 'KPI',
        icon: Target,
        visibleWhen: (c) => c.showKpi,
        children: [
          { key: 'kpi-impact', label: 'KPI Impact', icon: TrendingUp, href: '/kpi/intelligence' },
          { key: 'kpi-setup', label: 'KPI Setup', icon: SettingsIcon, href: '/kpi/configuration' },
          { key: 'kpi-turbo', label: 'KPI TurboCharge', icon: Rocket, href: '/kpi/turbocharge' },
          { key: 'workforce', label: 'Workforce Overview', icon: UsersRound, href: '/kpi/workforce-overview' },
        ],
      },
    ],
  },
  {
    key: 'admin',
    title: 'Admin',
    icon: ShieldCheck,
    hint: 'Platform access',
    items: [
      { key: 'company-access', label: 'Company Access', icon: Building2, href: '/admin/dashboard/company-access', visibleWhen: (c) => c.isDeveloper },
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
      entries.push({ kind: 'link', key: group.key, item: only, icon: group.icon, title: `${group.title}: ${group.hint}` });
    } else {
      entries.push({ kind: 'group', group: { ...group, items } });
    }
  }
  return entries;
}

export const isItemActive = (item: NavItem, pathname: string | null): boolean => !!pathname && pathname === item.href;

/** True when the node, or any page inside it, is the current page. */
export const nodeHasActive = (node: NavNode, pathname: string | null): boolean =>
  isParent(node) ? node.children.some((child) => isItemActive(child, pathname)) : isItemActive(node, pathname);

// ---- Routes that render the navigation ------------------------------------
// Every nav page, plus detail pages that belong to the learner flow but are not menu rows.
// /coach is excluded on purpose: it has its own full-height layout.
const DETAIL_PAGE_PREFIXES = ['/employee/training-plan', '/employee/module', '/employee/quiz', '/employee/assessment'];

export const NAV_PAGE_PREFIXES: string[] = Array.from(
  new Set([
    HOME_HREF,
    ACCOUNT_HREF,
    ...[...learnerGroups, ...managerGroups].flatMap((g) => g.items.flatMap((node) => (isParent(node) ? node.children : [node]).map((page) => page.href))),
    ...DETAIL_PAGE_PREFIXES,
  ])
).filter((href) => href !== COACH_HREF);
