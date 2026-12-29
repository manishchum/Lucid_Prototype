export type ContentFormat = "podcast" | "video"
export type FormatGroup = "podcast_only" | "video_only" | "both" | "neither"
export type Surface = "web" | "mobile"

/** Per-module, per-format stats (learner level). */
export interface FormatStats {
  learners: number
  sessions: number
  total_seconds: number
  avg_seconds: number | null // per session
  avg_seconds_per_learner: number | null
  avg_progress_pct: number | null // furthest point reached (skipping ahead raises it)
  avg_watched_pct: number | null // time actually played (skipping ahead does not)
  completion_pct: number | null // % of learners who completed
  completed_learners: number
  avg_content_seconds: number | null
  reach_pct: number | null // learners * 100 / openers
}

export interface ModuleRow {
  processed_module_id: string
  module_title: string | null
  openers: number
  podcast: FormatStats | null
  video: FormatStats | null
  total_sessions: number
  total_seconds: number
}

export interface SummaryStats {
  sessions: number
  learners: number
  total_seconds: number
  avg_seconds: number | null // per session
  avg_progress_pct: number | null
  avg_watched_pct: number | null
  completion_pct: number | null
}

export interface PeakCell {
  dow: number // 1 = Monday ... 7 = Sunday (selected timezone)
  hour: number // 0-23 (selected timezone)
  content_type: ContentFormat
  sessions: number
  learners: number
  watched_seconds: number
}

export interface OutcomeGroup {
  learners: number
  quizzed: number
  passed: number
  pass_rate: number | null
  avg_score_pct: number | null
}

export interface OutcomeRow {
  processed_module_id: string
  module_title: string | null
  groups: Record<FormatGroup, OutcomeGroup>
}

export interface LanguageRow {
  language: string
  content_type: ContentFormat
  learners: number
  sessions: number
  total_seconds: number
  avg_watched_pct: number | null
}

export interface UnconsumedRow {
  processed_module_id: string
  module_title: string | null
  has_podcast: boolean
  has_video: boolean
  openers: number
}

export interface DailyRow {
  day: string // YYYY-MM-DD
  content_type: ContentFormat
  sessions: number
  learners: number
  total_seconds: number
}

export interface InsightsHealth {
  last_received_at: string | null
  per_day: { day: string; sessions: number }[]
  by_surface: { surface: Surface; sessions: number }[]
  by_app_version: { surface: Surface; app_version: string | null; sessions: number }[]
}

export interface InsightsMeta {
  days: number
  from: string
  to: string
  custom_range: boolean
  company_id: string | null
  surface: Surface | null
  language: string | null
  exclude_internal: boolean
  timezone: string
  generated_at: string
  tracking_started_at: string | null
}

export interface ContentInsights {
  meta: InsightsMeta
  summary: { podcast: SummaryStats; video: SummaryStats; all: SummaryStats }
  modules: ModuleRow[]
  peak_times: PeakCell[]
  weekday_counts: Record<string, number>
  outcomes: OutcomeRow[]
  languages: LanguageRow[]
  unconsumed: UnconsumedRow[]
  daily: DailyRow[]
  health: InsightsHealth
}

export interface ModuleDetail {
  processed_module_id: string
  module_title: string | null
  meta: InsightsMeta
  by_format: {
    content_type: ContentFormat
    learners: number
    sessions: number
    total_seconds: number
    avg_watched_pct: number | null
    avg_progress_pct: number | null
    completion_pct: number | null
  }[]
  languages: LanguageRow[]
  surfaces: { surface: Surface; content_type: ContentFormat; sessions: number; learners: number }[]
  daily: DailyRow[]
  hours: { hour: number; content_type: ContentFormat; sessions: number }[]
}

export interface TimezoneOption {
  id: string
  label: string
}

export interface InsightsFilters {
  companies: { company_id: string; name: string | null }[]
  days: number[]
  surfaces: string[]
  languages: string[]
  timezones: TimezoneOption[]
  default_timezone: string
  max_range_days: number
}

export interface InsightsQuery {
  companyId: string // "all" or a company id
  days: number // preset; ignored when dateFrom + dateTo are set
  dateFrom: string | null // YYYY-MM-DD
  dateTo: string | null // YYYY-MM-DD
  surface: "all" | Surface
  language: string // "all" or a language
  excludeInternal: boolean
  tz: string
}

export const FORMAT_COLORS: Record<ContentFormat, string> = {
  podcast: "#6366f1", // indigo
  video: "#f59e0b", // amber
}
