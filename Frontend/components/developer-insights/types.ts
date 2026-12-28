export type ContentFormat = "podcast" | "video"
export type FormatGroup = "podcast_only" | "video_only" | "both" | "neither"

export interface FormatStats {
  learners: number
  sessions: number
  total_seconds: number
  avg_seconds: number | null
  avg_progress_pct: number | null // furthest point reached (skipping ahead raises it)
  avg_watched_pct: number | null // time actually played (skipping ahead does not)
  completion_pct: number | null
  completed_sessions: number
  avg_content_seconds: number | null
}

export interface ModuleRow {
  processed_module_id: string
  module_title: string | null
  podcast: FormatStats | null
  video: FormatStats | null
  total_sessions: number
  total_seconds: number
}

export interface SummaryStats {
  sessions: number
  learners: number
  total_seconds: number
  avg_seconds: number | null
  avg_progress_pct: number | null
  avg_watched_pct: number | null
  completion_pct: number | null
}

export interface PeakCell {
  dow: number // 1 = Monday ... 7 = Sunday (IST)
  hour: number // 0-23 (IST)
  content_type: ContentFormat
  sessions: number
  learners: number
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

export interface ContentInsights {
  summary: { podcast: SummaryStats; video: SummaryStats; all: SummaryStats }
  modules: ModuleRow[]
  peak_times: PeakCell[]
  outcomes: OutcomeRow[]
  meta: {
    days: number
    from: string
    to: string
    company_id: string | null
    surface: "web" | "mobile" | null
    timezone: string
    generated_at: string
  }
}

export interface InsightsFilters {
  companies: { company_id: string; name: string | null }[]
  days: number[]
  surfaces: string[]
}

export interface InsightsQuery {
  companyId: string // "all" or a company id
  days: number
  surface: "all" | "web" | "mobile"
}

export const FORMAT_COLORS: Record<ContentFormat, string> = {
  podcast: "#6366f1", // indigo
  video: "#f59e0b", // amber
}
