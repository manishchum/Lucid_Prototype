"use client"

import { useEffect, useMemo, useState } from "react"
import { useRouter } from "next/navigation"
import { Building2, Check, ChevronRight, ShieldCheck, Sparkles, SlidersHorizontal, Wand2, Globe, Smartphone, Layers, Eye, Mail, ExternalLink } from "lucide-react"

import { useAuth } from "@/contexts/auth-context"
import { useTenant } from "@/contexts/tenant-context"
import { fetchWithAuth } from "@/lib/fetch-with-auth"
import { ALL_LANGUAGES, getCompanyEnabledLanguages, groupLanguages, type Language } from '@/lib/languages'
import { useToast } from "@/hooks/use-toast"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { Switch } from "@/components/ui/switch"
import { VoiceCompanyAccessModal } from "@/components/voice-agents/VoiceCompanyAccessModal"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

const API_BASE = process.env.NEXT_PUBLIC_BACKEND_URL
const WEB_PORTAL_URL = "https://lucid.workfloww.ai/"
const PLAYSTORE_APP_URL = "https://play.google.com/store/apps/details?id=com.workfloww.lucidmobile&pcampaignid=web_share"

type SubscriptionTier = "tier_1" | "tier_2" | "tier_3"
type PlatformType = "web" | "mobile" | "both"
type AddonKey =
  | "lucid_studio"
  | "lucid_studio_textual"
  | "lucid_studio_podcast"
  | "lucid_studio_video"
  | "lucid_studio_video_slides"
  | "interactive_video"
  | "lucid_studio_video_interactive"
  | "lucid_studio_video_scorm"
  | "lucid_studio_mindmap"
  | "lucid_studio_infographic"
  | "lucid_studio_flashcard"
  | "chat_in_studio"
  | "chat_in_studio_textual"
  | "chat_in_studio_speech"
  | "task_management"
  | "task_management_textual"
  | "task_management_image"
  | "task_management_evaluation"
  | "task_management_audio"
  | "task_management_video"
  | "baseline_assessment"
  | "kpi"
  | "role_play"
  | "role_play_openai"
  | "role_play_gemini"
  | "reports"
  | "sprintverse"
  | "gamification"
  | "voice_agent"
  | "voice_notes"
  | "demo_multimodal_cap_2"
  | "ai_coach"
  | "coach"
  | "send_assigned_sprint_email"

type CompanyRecord = {
  company_id: string
  name?: string
  domain?: string
  company_logo?: string
  subscription_tier?: SubscriptionTier | string | null
  subscription_addons?: string[] | null
  platform_type?: PlatformType | string | null
  enabled_languages?: string[]
}

type FeatureDefinition = {
  id: AddonKey
  label: string
  description: string
  category: "core" | "addon"
  parentId?: AddonKey
}

const FEATURE_DEFINITIONS: FeatureDefinition[] = [
  {
    id: "lucid_studio",
    label: "Lucid Studio",
    description: "Unlock the main Lucid Studio workspace.",
    category: "core",
  },
  {
    id: "lucid_studio_textual",
    label: "Textual",
    description: "Enable text-based Lucid Studio generation and insights.",
    category: "core",
    parentId: "lucid_studio",
  },
  {
    id: "lucid_studio_podcast",
    label: "Podcast",
    description: "Enable Lucid Studio audio/podcast generation.",
    category: "core",
    parentId: "lucid_studio",
  },
  {
    id: "lucid_studio_video",
    label: "Video",
    description: "Enable Lucid Studio video generation.",
    category: "core",
    parentId: "lucid_studio",
  },
  {
    id: "lucid_studio_video_slides",
    label: "Presentation",
    description: "",
    category: "core",
    parentId: "lucid_studio_video",
  },
  {
    id: "interactive_video",
    label: "Interactive Video (Tag)",
    description: "Tag alias for interactive video generation.",
    category: "core",
    parentId: "lucid_studio_video",
  },
  {
    id: "lucid_studio_video_interactive",
    label: "Interactive",
    description: "",
    category: "core",
    parentId: "lucid_studio_video",
  },
  {
    id: "lucid_studio_video_scorm",
    label: "SCORM Interactive Avatar",
    description: "Generate LMS-compatible SCORM packages with optional avatar narration.",
    category: "core",
    parentId: "lucid_studio_video",
  },
  {
    id: "lucid_studio_mindmap",
    label: "Mindmap",
    description: "Enable Lucid Studio mindmap generation.",
    category: "core",
    parentId: "lucid_studio",
  },
  {
    id: "lucid_studio_infographic",
    label: "Infographic",
    description: "Enable Lucid Studio infographic generation.",
    category: "core",
    parentId: "lucid_studio",
  },
  {
    id: "lucid_studio_flashcard",
    label: "Flashcard",
    description: "Enable lucid studio flashcard generation.",
    category: "core",
    parentId: "lucid_studio",
  },
  {
    id: "kpi",
    label: "KPI",
    description: "Enable KPI intelligence and score tracking.",
    category: "addon",
  },
  {
    id: "chat_in_studio",
    label: "Chat in Studio",
    description: "Enable in-studio chat for guided conversations.",
    category: "core",
  },
  {
    id: "chat_in_studio_textual",
    label: "Textual Chat",
    description: "Enable textual chat option in module.",
    category: "core",
    parentId: "chat_in_studio",
  },
  {
    id: "chat_in_studio_speech",
    label: "Speech to Speech Chat",
    description: "Enable speech to speech option in module.",
    category: "core",
    parentId: "chat_in_studio",
  },
  {
    id: "task_management",
    label: "Task Management",
    description: "Expose task planning and management tools.",
    category: "core",
  },
  {
    id: "task_management_textual",
    label: "Text",
    description: "Text submission format",
    category: "core",
    parentId: "task_management",
  },
  {
    id: "task_management_image",
    label: "Image",
    description: "Image submission format",
    category: "core",
    parentId: "task_management",
  },
  {
    id: "task_management_evaluation",
    label: "Evaluation",
    description: "Evaluation/MCQ format",
    category: "core",
    parentId: "task_management",
  },
  {
    id: "task_management_audio",
    label: "Audio",
    description: "Audio submission format",
    category: "core",
    parentId: "task_management",
  },
  {
    id: "task_management_video",
    label: "Video",
    description: "Video submission format",
    category: "core",
    parentId: "task_management",
  },
  {
    id: "baseline_assessment",
    label: "Baseline Assessment",
    description: "Enable baseline assessment functionality.",
    category: "addon",
  },
  {
    id: "role_play",
    label: "Role Play",
    description: "Enable AI role-play practice sessions.",
    category: "addon",
  },
  {
    id: "role_play_openai",
    label: "OpenAI Realtime",
    description: "Use OpenAI Realtime engine for role-play sessions.",
    category: "addon",
    parentId: "role_play",
  },
  {
    id: "role_play_gemini",
    label: "Gemini Live",
    description: "Use Gemini Live engine for role-play sessions.",
    category: "addon",
    parentId: "role_play",
  },
  {
    id: "reports",
    label: "Reports",
    description: "Enable report generation and analytics.",
    category: "core",
  },
  {
    id: "sprintverse",
    label: "Sprintverse",
    description: "Enable Sprintverse for collaborative sprint planning.",
    category: "core",
  },
  {
    id: "gamification",
    label: "Gamification",
    description: "Enable AI-driven gamification sprints and drills.",
    category: "addon",
  },
  {
    id: "voice_agent",
    label: "Voice Agents",
    description: "Enable Voice Agents outbound campaign distribution and calling.",
    category: "addon",
  },
  {
    id: "voice_notes",
    label: "Voice Notes",
    description: "Enable Voice Notes on the employee welcome dashboard.",
    category: "addon",
  },
  {
    id: "ai_coach",
    label: "AI Performance Coach",
    description: "Enable AI Performance Coach, private coaching conversations, and Company Playbooks.",
    category: "addon",
  },
  {
    id: "demo_multimodal_cap_2",
    label: "Demo Mode (Cap 2 Multimodal Assets)",
    description: "Generates written content for all modules, but limits video, audio, mindmap, infographic & flashcard generation to the first 2 modules for fast and cost-effective client demos.",
    category: "addon",
  },
  {
    id: "send_assigned_sprint_email",
    label: "Send Assigned Sprint Email",
    description: "Send an email notification to users whenever a new sprint is assigned. (Welcome onboarding emails still send regardless of this toggle.)",
    category: "addon",
  },
]

const FEATURE_LABELS: Record<AddonKey, string> = FEATURE_DEFINITIONS.reduce((acc, feature) => {
  acc[feature.id] = feature.label
  return acc
}, {} as Record<AddonKey, string>)

const VALID_ADDON_KEYS = new Set<AddonKey>(FEATURE_DEFINITIONS.map((feature) => feature.id))

const LUCID_STUDIO_CHILDREN: AddonKey[] = [
  "lucid_studio_textual",
  "lucid_studio_podcast",
  "lucid_studio_video",
  "lucid_studio_mindmap",
  "lucid_studio_infographic",
  "lucid_studio_flashcard",
]

const LUCID_STUDIO_VIDEO_CHILDREN: AddonKey[] = [
  "lucid_studio_video_slides",
  "lucid_studio_video_interactive",
  "interactive_video",
  "lucid_studio_video_scorm",
]

const CHAT_IN_STUDIO_CHILDREN: AddonKey[] = [
  "chat_in_studio_textual",
  "chat_in_studio_speech",
]

const TASK_MANAGEMENT_CHILDREN: AddonKey[] = [
  "task_management_textual",
  "task_management_image",
  "task_management_evaluation",
  "task_management_audio",
  "task_management_video",
]

const ROLE_PLAY_CHILDREN: AddonKey[] = [
  "role_play_openai",
  "role_play_gemini",
]

function normalizeAddonKey(value: string): AddonKey | null {
  const normalized = String(value || "").trim().toLowerCase().replace(/[-\s]+/g, "_")
  return VALID_ADDON_KEYS.has(normalized as AddonKey) ? (normalized as AddonKey) : null
}

function normalizeAddons(values?: string[] | string | null): AddonKey[] {
  const rawValues = Array.isArray(values)
    ? values
    : typeof values === "string"
      ? (() => {
        try {
          const parsed = JSON.parse(values)
          return Array.isArray(parsed) ? parsed : String(values).split(",")
        } catch {
          return String(values).split(",")
        }
      })()
      : []

  return Array.from(
    new Set(
      rawValues
        .map((value) => normalizeAddonKey(String(value)))
        .filter((value): value is AddonKey => Boolean(value))
    )
  )
}

// Extract language codes from subscription_addons
function extractLanguageCodes(values?: string[] | string | null): string[] {
  const rawValues = Array.isArray(values)
    ? values
    : typeof values === "string"
      ? (() => {
        try {
          const parsed = JSON.parse(values)
          return Array.isArray(parsed) ? parsed : String(values).split(",")
        } catch {
          return String(values).split(",")
        }
      })()
      : []

  const validLangCodes = new Set(ALL_LANGUAGES.map((l) => l.code))
  return Array.from(
    new Set(
      rawValues
        .map((value) => String(value || "").trim().toLowerCase())
        .filter((value) => validLangCodes.has(value))
    )
  )
}
function getDefaultLanguageCodes(values?: string[] | string | null): string[] {
  const codes = new Set(extractLanguageCodes(values))
  codes.add("en")
  codes.add("hi")
  return Array.from(codes)
}

function getEffectiveAddons(company?: CompanyRecord | null): AddonKey[] {
  if (!company) return ["lucid_studio", "lucid_studio_textual"]

  const effectiveAddons = new Set(normalizeAddons(company.subscription_addons))

  // Default Lucid Studio and Textual to enabled on the company access page
  effectiveAddons.add("lucid_studio")
  effectiveAddons.add("lucid_studio_textual")

  if (effectiveAddons.has("task_management")) {
    effectiveAddons.add("task_management_textual")
  }

  if (effectiveAddons.has("chat_in_studio")) {
    effectiveAddons.add("chat_in_studio_textual")
  }

  const hasLucidChild = [
    "lucid_studio_textual",
    "lucid_studio_podcast",
    "lucid_studio_video",
    "lucid_studio_mindmap",
    "lucid_studio_infographic",
    "lucid_studio_flashcard",
  ].some((child) => effectiveAddons.has(child as AddonKey))

  if (hasLucidChild) {
    effectiveAddons.add("lucid_studio")
  }

  const hasChatChild = [
    "chat_in_studio_textual",
    "chat_in_studio_speech",
  ].some((child) => effectiveAddons.has(child as AddonKey))

  const hasTaskChild = TASK_MANAGEMENT_CHILDREN.some((child) => effectiveAddons.has(child as AddonKey))
  const hasRolePlayChild = ROLE_PLAY_CHILDREN.some((child) => effectiveAddons.has(child as AddonKey))
  const hasVideoChild = LUCID_STUDIO_VIDEO_CHILDREN.some((child) => effectiveAddons.has(child as AddonKey))

  if (hasLucidChild || hasVideoChild) {
    effectiveAddons.add("lucid_studio")
  }

  if (hasVideoChild) {
    effectiveAddons.add("lucid_studio_video")
  }

  if (hasChatChild) {
    effectiveAddons.add("chat_in_studio")
  }

  if (hasTaskChild) {
    effectiveAddons.add("task_management")
  }

  if (hasRolePlayChild) {
    effectiveAddons.add("role_play")
  }

  if (effectiveAddons.has("role_play") && !effectiveAddons.has("role_play_openai") && !effectiveAddons.has("role_play_gemini")) {
    effectiveAddons.add("role_play_gemini")
  }

  if (effectiveAddons.has("lucid_studio_video") && !effectiveAddons.has("lucid_studio_video_slides") && !effectiveAddons.has("lucid_studio_video_interactive") && !effectiveAddons.has("interactive_video") && !effectiveAddons.has("lucid_studio_video_scorm")) {
    effectiveAddons.add("lucid_studio_video_interactive")
  }

  // Keep interactive_video and lucid_studio_video_interactive in sync
  if (effectiveAddons.has("interactive_video") && !effectiveAddons.has("lucid_studio_video_interactive")) {
    effectiveAddons.add("lucid_studio_video_interactive")
  } else if (effectiveAddons.has("lucid_studio_video_interactive") && !effectiveAddons.has("interactive_video")) {
    effectiveAddons.add("interactive_video")
  }

  return Array.from(effectiveAddons)
}

function extractPlatformType(company?: CompanyRecord | null): PlatformType {
  if (!company) return "web"
  const rawPt = String(company.platform_type || "").trim().toLowerCase()
  if (rawPt === "web" || rawPt === "mobile" || rawPt === "both") {
    return rawPt as PlatformType
  }
  const rawAddons = Array.isArray(company.subscription_addons) ? company.subscription_addons : []
  if (rawAddons.includes("platform_mobile")) return "mobile"
  if (rawAddons.includes("platform_both")) return "both"
  if (rawAddons.includes("platform_web")) return "web"
  return "web"
}

function deriveFrontendTier(addons: AddonKey[]): SubscriptionTier | null {
  const current = new Set(addons)
  if (current.has("task_management")) return "tier_3"
  if (
    current.has("chat_in_studio") ||
    current.has("chat_in_studio_textual") ||
    current.has("chat_in_studio_speech")
  ) return "tier_2"
  if (current.has("lucid_studio")) return "tier_1"
  return null
}

function isLucidStudioEnabled(addons: AddonKey[]) {
  const current = new Set(addons)
  return current.has("lucid_studio")
}

export default function CompanyAccessPage() {
  const router = useRouter()
  const { user, loading: authLoading, isDeveloper, userId } = useAuth()
  const { availableCompanies, loadingCompanies, isDeveloperMode, activeCompanyId, setActiveCompanyId, updateCompanyInContext } = useTenant()
  const { toast } = useToast()

  const [companies, setCompanies] = useState<CompanyRecord[]>([])
  const [selectedCompanyId, setSelectedCompanyId] = useState<string>("")
  const [voiceAccessModalOpen, setVoiceAccessModalOpen] = useState<boolean>(false)
  const [draftAddons, setDraftAddons] = useState<AddonKey[]>([])
  const [draftLanguages, setDraftLanguages] = useState<string[]>([])
  const [draftPlatformType, setDraftPlatformType] = useState<PlatformType>("web")
  const [previewModalOpen, setPreviewModalOpen] = useState(false)
  const [previewModalPlatform, setPreviewModalPlatform] = useState<PlatformType>("web")
  const [saving, setSaving] = useState(false)
  const [searchTerm, setSearchTerm] = useState("")
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")

  useEffect(() => {
    if (!authLoading && (!user || !isDeveloper)) {
      router.replace("/admin/dashboard/analytics")
    }
  }, [authLoading, user, isDeveloper, router])

  useEffect(() => {
    setCompanies((availableCompanies as CompanyRecord[]).map((company) => {
      const rawAddons = Array.isArray(company.subscription_addons) ? company.subscription_addons : []
      return {
        ...company,
        subscription_addons: normalizeAddons(rawAddons),
        enabled_languages: extractLanguageCodes(rawAddons),
        platform_type: extractPlatformType(company),
      }
    }))
  }, [availableCompanies])

  useEffect(() => {
    if (!companies.length) return

    const preferredId =
      (activeCompanyId && companies.some((company) => company.company_id === activeCompanyId) && activeCompanyId) ||
      companies[0]?.company_id ||
      ""

    if (preferredId && preferredId !== selectedCompanyId) {
      setSelectedCompanyId(preferredId)
      return
    }
  }, [companies, selectedCompanyId, activeCompanyId])

  const selectedCompany = useMemo(
    () => companies.find((company) => company.company_id === selectedCompanyId) || null,
    [companies, selectedCompanyId]
  )

  useEffect(() => {
    if (!selectedCompany) return
    setDraftAddons(getEffectiveAddons(selectedCompany))
    // Extract language codes directly from subscription_addons
    const langs = getDefaultLanguageCodes(selectedCompany.subscription_addons)
    setDraftLanguages(langs)
    setDraftPlatformType(extractPlatformType(selectedCompany))
  }, [selectedCompany])

  const filteredCompanies = useMemo(() => {
    const term = searchTerm.trim().toLowerCase()
    if (!term) return companies
    return companies.filter((company) => {
      return [company.name, company.domain, company.company_id].some((value) =>
        String(value || "").toLowerCase().includes(term)
      )
    })
  }, [companies, searchTerm])

  const selectedFeatures = useMemo(
    () => FEATURE_DEFINITIONS.filter((feature) => draftAddons.includes(feature.id)),
    [draftAddons]
  )

  const frontendTierLabel = useMemo(() => deriveFrontendTier(draftAddons), [draftAddons])

  const handleToggleAddon = (addon: AddonKey, enabled: boolean) => {
    setDraftAddons((current) => {
      const next = new Set(current)

      if (enabled) {
        next.add(addon)
        if (LUCID_STUDIO_CHILDREN.includes(addon)) {
          next.add("lucid_studio")
        }
        if (LUCID_STUDIO_VIDEO_CHILDREN.includes(addon)) {
          next.add("lucid_studio_video")
          next.add("lucid_studio")
        }
        if (CHAT_IN_STUDIO_CHILDREN.includes(addon)) {
          next.add("chat_in_studio")
        }
        if (TASK_MANAGEMENT_CHILDREN.includes(addon)) {
          next.add("task_management")
        }
        if (ROLE_PLAY_CHILDREN.includes(addon)) {
          next.add("role_play")
        }

        // Mutually exclusive: role_play_openai vs role_play_gemini
        if (addon === "role_play_openai") {
          next.delete("role_play_gemini")
        }
        if (addon === "role_play_gemini") {
          next.delete("role_play_openai")
        }

        // Mutually exclusive: one Lucid Studio video generation mode per company.
        if (addon === "lucid_studio_video_slides") {
          next.delete("lucid_studio_video_interactive")
          next.delete("interactive_video")
          next.delete("lucid_studio_video_scorm")
        }
        if (addon === "lucid_studio_video_interactive" || addon === "interactive_video") {
          next.delete("lucid_studio_video_slides")
          next.delete("lucid_studio_video_scorm")
          next.add("lucid_studio_video_interactive")
          next.add("interactive_video")
        }
        if (addon === "lucid_studio_video_scorm") {
          next.delete("lucid_studio_video_slides")
          next.delete("lucid_studio_video_interactive")
          next.delete("interactive_video")
        }

        // Auto-enable default engine variant if parent role_play is toggled on
        if (addon === "role_play") {
          if (!next.has("role_play_openai") && !next.has("role_play_gemini")) {
            next.add("role_play_gemini")
          }
        }

        // Auto-enable default video mode variant if parent lucid_studio_video is toggled on
        if (addon === "lucid_studio_video") {
          if (!next.has("lucid_studio_video_slides") && !next.has("lucid_studio_video_interactive") && !next.has("interactive_video")) {
            next.add("lucid_studio_video_interactive")
            next.add("interactive_video")
          }
        }

        // Auto-enable textual variants if parent is toggled on
        if (addon === "chat_in_studio") {
          next.add("chat_in_studio_textual")
        }
        if (addon === "task_management") {
          next.add("task_management_textual")
        }
      } else {
        next.delete(addon)
        if (addon === "lucid_studio") {
          LUCID_STUDIO_CHILDREN.forEach((child) => next.delete(child))
          LUCID_STUDIO_VIDEO_CHILDREN.forEach((child) => next.delete(child))
        }
        if (addon === "lucid_studio_video") {
          LUCID_STUDIO_VIDEO_CHILDREN.forEach((child) => next.delete(child))
        }
        if (addon === "lucid_studio_video_interactive") {
          next.delete("interactive_video")
        }
        if (addon === "interactive_video") {
          next.delete("lucid_studio_video_interactive")
        }
        if (addon === "chat_in_studio") {
          CHAT_IN_STUDIO_CHILDREN.forEach((child) => next.delete(child))
        }
        // Check task management
        if (addon === "task_management") {
          TASK_MANAGEMENT_CHILDREN.forEach((child) => next.delete(child))
        }
        if (addon === "role_play") {
          ROLE_PLAY_CHILDREN.forEach((child) => next.delete(child))
        }
      }

      return Array.from(next)
    })
  }
  console.log("Draft Addons:", draftAddons);

  console.log(
    JSON.stringify({
      subscription_addons: draftAddons,
    })
  );

  const handleSave = async () => {
    if (!selectedCompanyId || !userId) return

    setSaving(true)
    setError("")
    setSuccess("")

    try {
      const cleanAddons = draftAddons.filter(
        (a) => a !== ("platform_web" as any) && a !== ("platform_mobile" as any) && a !== ("platform_both" as any)
      )

      const res = await fetchWithAuth(`${API_BASE}/api/companies/${encodeURIComponent(selectedCompanyId)}`, {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          "X-User-ID": userId,
        },
        body: JSON.stringify({
          subscription_addons: Array.from(
            new Set([
              ...cleanAddons,
              "lucid_studio",
              "lucid_studio_textual",
              // append selected language codes so backend stores them in same column
              ...draftLanguages,
              `platform_${draftPlatformType}`,
            ])
          ),
          platform_type: draftPlatformType,
        }),
      })

      const payload = await res.json().catch(() => null)
      if (!res.ok) {
        throw new Error(payload?.detail || payload?.error || "Failed to save company access")
      }

      const updatedCompany = Array.isArray(payload?.data)
        ? payload.data[0]
        : payload?.data || payload?.company || null

      if (updatedCompany?.company_id) {
        // Extract addons and languages separately from raw subscription_addons
        const allItems = Array.isArray(updatedCompany.subscription_addons) ? updatedCompany.subscription_addons : []
        const savedLangs = extractLanguageCodes(allItems)

        setCompanies((current) =>
          current.map((company) =>
            company.company_id === updatedCompany.company_id
              ? {
                ...company,
                ...updatedCompany,
                subscription_addons: normalizeAddons(allItems), // normalized addons only for logic
                enabled_languages: savedLangs, // preserve languages separately
                platform_type: draftPlatformType,
              }
              : company
          )
        )
        setDraftLanguages(savedLangs)
        setDraftPlatformType(draftPlatformType)
        updateCompanyInContext?.(updatedCompany.company_id, {
          ...updatedCompany,
          subscription_addons: allItems,
          platform_type: draftPlatformType,
        })
      }

      setSuccess("Company access saved successfully.")
      toast({
        title: "Company access updated",
        description: `${selectedCompany?.name || selectedCompanyId} status updated successfully.`,
      })
    } catch (err: any) {
      setError(err?.message || "Failed to save company access")
    } finally {
      setSaving(false)
    }
  }

  if (authLoading || loadingCompanies) {
    return (
      <div className="min-h-screen bg-[radial-gradient(circle_at_top_left,_rgba(56,189,248,0.15),_transparent_35%),radial-gradient(circle_at_bottom_right,_rgba(15,23,42,0.12),_transparent_30%),linear-gradient(180deg,_#f8fafc_0%,_#eef2ff_100%)] flex items-center justify-center px-4">
        <Card className="w-full max-w-lg border-slate-200 shadow-xl">
          <CardContent className="p-8 text-center space-y-4">
            <div className="mx-auto h-14 w-14 rounded-2xl bg-slate-900 text-white flex items-center justify-center">
              <Building2 className="h-7 w-7" />
            </div>
            <div>
              <p className="text-lg font-semibold text-slate-900">Loading company access console</p>
              <p className="text-sm text-slate-500">Preparing developer tools and company list.</p>
            </div>
          </CardContent>
        </Card>
      </div>
    )
  }

  if (!isDeveloper || !isDeveloperMode) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center px-4">
        <Card className="w-full max-w-lg border-slate-200 shadow-lg">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-slate-900">
              <ShieldCheck className="h-5 w-5 text-slate-700" />
              Developer access only
            </CardTitle>
            <CardDescription>This page is restricted to the developer role.</CardDescription>
          </CardHeader>
          <CardContent>
            <Button onClick={() => router.replace("/admin/dashboard/analytics")} className="w-full">
              Go to analytics
            </Button>
          </CardContent>
        </Card>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-[radial-gradient(circle_at_top_left,_rgba(56,189,248,0.18),_transparent_28%),radial-gradient(circle_at_top_right,_rgba(15,23,42,0.12),_transparent_25%),linear-gradient(180deg,_#f8fafc_0%,_#eef2ff_100%)]">
      <div className="mx-auto max-w-7xl px-4 py-6 md:px-6 lg:px-8">
        <div className="mb-6 rounded-3xl border border-slate-200 bg-white/85 shadow-xl backdrop-blur">
          <div className="flex flex-col gap-4 p-6 md:p-8 lg:flex-row lg:items-end lg:justify-between">
            <div className="max-w-3xl space-y-3">
              <Badge variant="outline" className="border-slate-200 bg-slate-50 text-slate-700">
                <Sparkles className="mr-1.5 h-3.5 w-3.5" />
                Developer console
              </Badge>
              <div>
                <h1 className="text-3xl font-black tracking-tight text-slate-950 md:text-4xl">
                  Company access plans
                </h1>
                <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600 md:text-base">
                  Toggle each feature independently. Tiers are now a frontend-only summary derived from the selected features.
                </p>
              </div>
            </div>

            {/* <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
              {FEATURE_DEFINITIONS.map((feature) => (
                <div
                  key={feature.id}
                  className="rounded-2xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700"
                >
                  {feature.label}
                </div>
              ))}
            </div> */}
          </div>
        </div>

        {error && (
          <Alert variant="destructive" className="mb-4">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}

        {success && (
          <Alert className="mb-4 border-emerald-200 bg-emerald-50 text-emerald-900">
            <AlertDescription>{success}</AlertDescription>
          </Alert>
        )}

        <div className="grid gap-6 lg:grid-cols-[340px_minmax(0,1fr)] min-h-[720px] lg:overflow-hidden w-full">
          <Card className="border-slate-200 shadow-lg h-[500px] lg:h-[1360px] flex flex-col overflow-hidden min-w-0">
            <CardHeader className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <CardTitle className="text-slate-950">Companies</CardTitle>
                  <CardDescription>Select a company to configure access.</CardDescription>
                </div>
                <Badge variant="outline">{filteredCompanies.length}</Badge>
              </div>

              <div className="space-y-2">
                <Label htmlFor="company-search" className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Search
                </Label>
                <Input
                  id="company-search"
                  value={searchTerm}
                  onChange={(event) => setSearchTerm(event.target.value)}
                  placeholder="Search by company name or domain"
                  className="bg-white"
                />
              </div>
            </CardHeader>

            <CardContent className="flex-1 overflow-hidden p-0">

              <div className="h-full overflow-y-auto px-6 pb-6">
                {filteredCompanies.length === 0 ? (
                  <div className="rounded-2xl border border-dashed border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
                    No companies match your search.
                  </div>
                ) : (
                  <div className="flex flex-col gap-3">
                    {filteredCompanies.map((company) => {
                      const addons = getEffectiveAddons(company)
                      const selected = company.company_id === selectedCompanyId

                      return (
                        <button
                          key={company.company_id}
                          type="button"
                          onClick={() => {
                            setActiveCompanyId(company.company_id)
                            setSelectedCompanyId(company.company_id)
                          }}
                          className={`w-full rounded-2xl border px-4 py-4 text-left transition-all ${selected
                            ? "border-slate-950 bg-slate-950 text-white shadow-lg"
                            : "border-slate-200 bg-white hover:border-slate-400 hover:bg-slate-50"
                            }`}
                        >
                          <div className="flex items-start justify-between gap-3">
                            <div className="min-w-0">
                              <div className="flex items-center gap-2">
                                <Building2 className={`h-4 w-4 ${selected ? "text-white" : "text-slate-500"}`} />
                                <p className="truncate font-semibold">{company.name || company.company_id}</p>
                              </div>
                              <p className={`mt-1 truncate text-xs ${selected ? "text-slate-300" : "text-slate-500"}`}>
                                {company.domain || company.company_id}
                              </p>
                            </div>
                            <ChevronRight className={`h-4 w-4 ${selected ? "text-white" : "text-slate-400"}`} />
                          </div>

                          <div className="mt-3 flex flex-wrap gap-2">
                            <Badge variant={selected ? "secondary" : "outline"} className={selected ? "text-slate-900" : ""}>
                              {addons.length}/{FEATURE_DEFINITIONS.length} features
                            </Badge>
                            <Badge variant="outline" className={`text-[10px] font-semibold ${selected ? "border-white/30 text-white bg-white/10" : "border-slate-200 text-slate-600"}`}>
                              {extractPlatformType(company) === "web" ? "🌐 Web" : extractPlatformType(company) === "mobile" ? "📱 Mobile" : "🌐📱 Both"}
                            </Badge>
                          </div>
                        </button>
                      )
                    })}
                  </div>
                )}
              </div>
            </CardContent>
          </Card>

          <Card className="border-slate-200 shadow-lg h-[800px] lg:h-full overflow-hidden flex flex-col min-w-0">
            <CardHeader className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <CardTitle className="text-slate-950">
                    {selectedCompany?.name || "Select a company"}
                  </CardTitle>
                  <CardDescription>
                    {selectedCompany?.domain || selectedCompany?.company_id || "Choose a company from the list"}
                  </CardDescription>
                </div>
                <Badge variant="outline" className="border-slate-300">
                  <SlidersHorizontal className="mr-1.5 h-3.5 w-3.5" />
                  Addon-driven access
                </Badge>
              </div>
            </CardHeader>

            <CardContent className="flex flex-1 flex-col overflow-hidden">
              <div className="min-h-0 flex-1 space-y-6 overflow-y-auto overflow-x-hidden pr-1 scrollbar-thin scrollbar-thumb-slate-400/60 scrollbar-track-slate-100">
                {/* Company Platform Mode Selector */}
                <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <div className="flex items-center justify-between gap-3 mb-2.5">
                    <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                      Platform
                    </span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setPreviewModalPlatform(draftPlatformType)
                        setPreviewModalOpen(true)
                      }}
                      className="h-7 text-xs text-blue-600 hover:text-blue-700 hover:bg-blue-50 px-2"
                    >
                      <Eye className="mr-1.5 h-3.5 w-3.5" />
                      Preview Email
                    </Button>
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    <button
                      type="button"
                      onClick={() => setDraftPlatformType("web")}
                      className={`h-10 rounded-xl text-xs font-semibold transition-all border ${draftPlatformType === "web"
                        ? "border-slate-950 bg-slate-950 text-white shadow-sm"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                        }`}
                    >
                      Web
                    </button>
                    <button
                      type="button"
                      onClick={() => setDraftPlatformType("mobile")}
                      className={`h-10 rounded-xl text-xs font-semibold transition-all border ${draftPlatformType === "mobile"
                        ? "border-slate-950 bg-slate-950 text-white shadow-sm"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                        }`}
                    >
                      Mobile
                    </button>
                    <button
                      type="button"
                      onClick={() => setDraftPlatformType("both")}
                      className={`h-10 rounded-xl text-xs font-semibold transition-all border ${draftPlatformType === "both"
                        ? "border-slate-950 bg-slate-950 text-white shadow-sm"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                        }`}
                    >
                      Both
                    </button>
                  </div>
                </div>

                <div className="flex items-center justify-between pt-2">
                  <h4 className="text-sm font-bold text-slate-900 uppercase tracking-wider">Features & Addons</h4>
                  <p className="text-xs text-slate-500">Enable or disable specific features below</p>
                </div>

                <div className="grid gap-4 md:grid-cols-2">
                  {FEATURE_DEFINITIONS.map((feature) => {
                    const checked = draftAddons.includes(feature.id)
                    const isLucidChild = feature.parentId === "lucid_studio"
                    const parentEnabled = feature.parentId === "lucid_studio"
                      ? draftAddons.includes("lucid_studio")
                      : false

                    if (isLucidChild && !parentEnabled) {
                      return null
                    }

                    const isMandatory =
                      feature.id === "lucid_studio" ||
                      feature.id === "lucid_studio_textual";

                    if (feature.parentId === "task_management" || feature.parentId === "chat_in_studio" || feature.parentId === "role_play" || feature.parentId === "lucid_studio_video") return null

                    return (
                      <div
                        key={feature.id}
                        className={`rounded-3xl border p-5 transition-all ${checked ? "border-slate-950 bg-slate-950 text-white" : "border-slate-200 bg-white"
                          } ${isLucidChild ? "md:ml-8" : ""}`}
                      >
                        <div className="flex items-start sm:items-center justify-between gap-4">
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2">
                              <Wand2 className={`h-4 w-4 ${checked ? "text-cyan-300" : "text-slate-500"}`} />
                              <p className="font-semibold">{feature.label}</p>
                              <Badge
                                variant="outline"
                                className={`ml-1 border-transparent text-[10px] uppercase tracking-wide ${checked ? "bg-white/10 text-slate-200" : "bg-slate-100 text-slate-500"
                                  }`}
                              >
                                {feature.category}
                              </Badge>
                            </div>
                            <p className={`mt-1 text-sm ${checked ? "text-slate-300" : "text-slate-500"}`}>
                              {feature.description}
                            </p>
                          </div>
                          <Switch
                            checked={checked}
                            onCheckedChange={(value) => {
                              if (!isMandatory) {
                                handleToggleAddon(feature.id, Boolean(value))
                              }
                            }}
                            disabled={isMandatory || (isLucidChild && !parentEnabled)}
                            className="shrink-0"
                          />
                        </div>
                        {isLucidChild && !parentEnabled && (
                          <p className="mt-2 text-xs text-slate-500">Enable Lucid Studio to unlock this feature.</p>
                        )}

                        {/* Inline Voice Agents allocation & employee access trigger */}
                        {feature.id === "voice_agent" && checked && selectedCompany && (
                          <div className="mt-4 pt-4 border-t border-slate-800/80 flex items-center justify-between gap-3">
                            <span className="text-xs text-slate-300">
                              Configure campaign allocations &amp; employee permissions
                            </span>
                            <button
                              type="button"
                              onClick={() => setVoiceAccessModalOpen(true)}
                              className="px-3 py-1.5 rounded-xl bg-white/10 hover:bg-white/20 text-xs font-medium text-white border border-white/20 transition-colors shrink-0"
                            >
                              Manage Campaign &amp; Employee Access
                            </button>
                          </div>
                        )}

                        {/* Inline sub-toggles for Chat in Studio */}
                        {feature.id === "chat_in_studio" && checked && (
                          <div className="mt-4 pt-4 border-t border-slate-100 flex flex-wrap gap-2">
                            {FEATURE_DEFINITIONS.filter(f => f.parentId === "chat_in_studio").map(childFeature => {
                              const childChecked = draftAddons.includes(childFeature.id)
                              const isChildMandatory = childFeature.id === "chat_in_studio_textual"

                              return (
                                <label key={childFeature.id} className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-full border text-xs font-medium cursor-pointer transition-colors ${childChecked ? "bg-slate-900 border-slate-900 text-white" : "bg-white border-slate-200 text-slate-600 hover:bg-slate-50"} ${isChildMandatory ? "opacity-70 cursor-not-allowed" : ""}`}>
                                  <input
                                    type="checkbox"
                                    className="sr-only"
                                    checked={childChecked}
                                    onChange={(e) => {
                                      if (!isChildMandatory) {
                                        handleToggleAddon(childFeature.id, e.target.checked)
                                      }
                                    }}
                                    disabled={isChildMandatory}
                                  />
                                  <span>{childFeature.label}</span>
                                </label>
                              )
                            })}
                          </div>
                        )}

                        {/* Inline sub-toggles for Task Management */}
                        {feature.id === "task_management" && checked && (
                          <div className="mt-4 pt-4 border-t border-slate-100 flex flex-wrap gap-2">
                            {FEATURE_DEFINITIONS.filter(f => f.parentId === "task_management").map(childFeature => {
                              const childChecked = draftAddons.includes(childFeature.id)
                              const isChildMandatory = childFeature.id === "task_management_textual"

                              return (
                                <label key={childFeature.id} className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-full border text-xs font-medium cursor-pointer transition-colors ${childChecked ? "bg-slate-900 border-slate-900 text-white" : "bg-white border-slate-200 text-slate-600 hover:bg-slate-50"} ${isChildMandatory ? "opacity-70 cursor-not-allowed" : ""}`}>
                                  <input
                                    type="checkbox"
                                    className="sr-only"
                                    checked={childChecked}
                                    onChange={(e) => {
                                      if (!isChildMandatory) {
                                        handleToggleAddon(childFeature.id, e.target.checked)
                                      }
                                    }}
                                    disabled={isChildMandatory}
                                  />
                                  <span>{childFeature.label}</span>
                                </label>
                              )
                            })}
                          </div>
                        )}

                        {/* Inline sub-toggles for Role Play */}
                        {feature.id === "role_play" && checked && (
                          <div className="mt-4 pt-4 border-t border-slate-800/80 flex flex-wrap gap-2">
                            {FEATURE_DEFINITIONS.filter(f => f.parentId === "role_play").map(childFeature => {
                              const childChecked = draftAddons.includes(childFeature.id)

                              return (
                                <label
                                  key={childFeature.id}
                                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-medium cursor-pointer transition-colors ${childChecked
                                    ? "bg-cyan-500/20 border-cyan-400/50 text-cyan-200"
                                    : "bg-white/10 border-white/20 text-slate-300 hover:bg-white/20"
                                    }`}
                                >
                                  <input
                                    type="radio"
                                    name="role_play_engine_toggle"
                                    className="sr-only"
                                    checked={childChecked}
                                    onChange={() => {
                                      handleToggleAddon(childFeature.id, true)
                                    }}
                                  />
                                  <span>{childFeature.label}</span>
                                </label>
                              )
                            })}
                          </div>
                        )}

                        {/* Inline sub-toggles for Video Generation Mode */}
                        {feature.id === "lucid_studio_video" && checked && (
                          <div className="mt-4 pt-4 border-t border-slate-800/80 space-y-2.5">
                            <div className="flex items-center justify-between">
                              {/* <span className="text-xs font-semibold text-slate-300 uppercase tracking-wider">
                                Video Generation Mode
                              </span> */}
                              {/* <Badge
                                variant="outline"
                                className="border-cyan-500/30 bg-cyan-950/40 text-[10px] text-cyan-300 font-normal py-0"
                              >
                                Mutually Exclusive
                              </Badge> */}
                            </div>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                              {FEATURE_DEFINITIONS.filter(f => f.parentId === "lucid_studio_video" && f.id !== "interactive_video").map(childFeature => {
                                const childChecked = draftAddons.includes(childFeature.id)

                                return (
                                  <label
                                    key={childFeature.id}
                                    className={`relative flex items-start gap-2.5 p-3 rounded-2xl border text-xs cursor-pointer transition-all ${childChecked
                                      ? "bg-cyan-500/15 border-cyan-400/60 text-white shadow-sm ring-1 ring-cyan-400/40"
                                      : "bg-slate-900/60 border-slate-800 text-slate-300 hover:bg-slate-900 hover:border-slate-700"
                                      }`}
                                  >
                                    <input
                                      type="radio"
                                      name="video_mode_toggle"
                                      className="sr-only"
                                      checked={childChecked}
                                      onChange={() => {
                                        handleToggleAddon(childFeature.id, true)
                                      }}
                                    />
                                    <div className={`mt-0.5 h-4 w-4 rounded-full border flex items-center justify-center shrink-0 transition-colors ${childChecked
                                      ? "border-cyan-400 bg-cyan-400/20"
                                      : "border-slate-600 bg-slate-800/50"
                                      }`}>
                                      {childChecked && (
                                        <div className="h-1.5 w-1.5 rounded-full bg-cyan-300" />
                                      )}
                                    </div>
                                    <div className="min-w-0 flex-1">
                                      <p className="font-semibold leading-tight text-slate-100">{childFeature.label}</p>
                                      <p className="mt-1 text-[11px] text-slate-400 leading-snug">
                                        {childFeature.description}
                                      </p>
                                    </div>
                                  </label>
                                )
                              })}
                            </div>
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
                <div className="mt-6 rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="font-semibold text-slate-900">Allowed Languages for Lucid Studio</p>
                  <p className="text-sm text-slate-500">Select which languages this company can generate audio/video/translations in.</p>
                  <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {(() => {
                      const grouped = groupLanguages(ALL_LANGUAGES);
                      return (
                        <>
                          <div>
                            <div className="text-xs font-semibold text-slate-500 mb-2">International</div>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                              {grouped.international.map((lang) => (
                                <label key={lang.code} className="inline-flex items-center gap-2 text-sm">
                                  <input
                                    type="checkbox"
                                    checked={draftLanguages.includes(lang.code)}
                                    onChange={(e) => {
                                      setDraftLanguages((cur) => {
                                        const next = new Set(cur);
                                        if (e.target.checked) next.add(lang.code);
                                        else next.delete(lang.code);
                                        return Array.from(next);
                                      });
                                    }}
                                  />
                                  <span className="text-slate-700">{lang.name}</span>
                                </label>
                              ))}
                            </div>
                          </div>
                          <div>
                            <div className="text-xs font-semibold text-slate-500 mb-2">Indian Languages</div>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                              {grouped.indian.map((lang) => (
                                <label key={lang.code} className="inline-flex items-center gap-2 text-sm">
                                  <input
                                    type="checkbox"
                                    checked={draftLanguages.includes(lang.code)}
                                    onChange={(e) => {
                                      setDraftLanguages((cur) => {
                                        const next = new Set(cur);
                                        if (e.target.checked) next.add(lang.code);
                                        else next.delete(lang.code);
                                        return Array.from(next);
                                      });
                                    }}
                                  />
                                  <span className="text-slate-700">{lang.name}</span>
                                </label>
                              ))}
                            </div>
                          </div>
                          <p className="mt-3 text-xs text-slate-500 col-span-full"> Database supports English, Hindi, Kannada, Bengali, Spanish, French, German. For other languages, add columns in database </p>
                        </>
                      )
                    })()}
                  </div>
                </div>

                <Separator />

                {/* <div className="rounded-3xl border border-slate-200 bg-slate-50 p-5">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <p className="font-semibold text-slate-900">Frontend tier preview</p>
                      <p className="text-sm text-slate-500">This is only for display. Save actions write add-ons only.</p>
                    </div>
                  </div>
                  <div className="mt-4 flex flex-wrap gap-2">
                    {selectedFeatures.length === 0 ? (
                      <Badge variant="outline">No features selected</Badge>
                    ) : (
                      selectedFeatures.map((feature) => (
                        <Badge key={feature.id} variant="secondary" className="bg-white text-slate-800">
                          <Check className="mr-1 h-3.5 w-3.5" />
                          {FEATURE_LABELS[feature.id]}
                        </Badge>
                      ))
                    )}
                  </div>
                </div> */}
              </div>
            </CardContent>
            <div className="flex flex-col gap-3 rounded-b-3xl border-t border-slate-200 bg-white/95 p-4 shadow-lg backdrop-blur sm:flex-row sm:items-center sm:justify-between">
              <div className="text-sm text-slate-500">
                Changes are saved to the selected company record.
              </div>
              <div className="flex gap-3">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => {
                    if (!selectedCompany) return
                    setDraftAddons(getEffectiveAddons(selectedCompany))
                    setDraftLanguages(extractLanguageCodes(selectedCompany.subscription_addons))
                    setDraftPlatformType(extractPlatformType(selectedCompany))
                  }}
                  disabled={!selectedCompany || saving}
                  className="shrink-0"
                >
                  Reset
                </Button>
                <Button
                  type="button"
                  onClick={handleSave}
                  disabled={!selectedCompanyId || saving}
                  className="shrink-0 bg-blue-600 hover:bg-blue-700 text-white font-medium py-2 px-4 rounded disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {saving ? "Saving..." : "Save Access"}
                </Button>
              </div>
            </div>
          </Card>
        </div>
      </div>

      {/* Onboarding Email Preview Modal */}
      <Dialog open={previewModalOpen} onOpenChange={setPreviewModalOpen}>
        <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto p-0 rounded-2xl border-slate-200">
          <DialogHeader className="p-6 pb-2 border-b border-slate-100">
            <div className="flex items-center justify-between">
              <div>
                <DialogTitle className="text-lg font-bold text-slate-900 flex items-center gap-2">
                  <Mail className="h-5 w-5 text-blue-600" />
                  Onboarding Email Preview
                </DialogTitle>
                <DialogDescription className="text-xs text-slate-500 mt-1">
                  This is the exact email new users receive when onboarded to {selectedCompany?.name || "your organization"}.
                </DialogDescription>
              </div>
            </div>

            {/* Platform Preview Tabs */}
            <div className="flex rounded-xl bg-slate-100 p-1 mt-3">
              <button
                type="button"
                onClick={() => setPreviewModalPlatform("web")}
                className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-semibold transition-all flex items-center justify-center gap-1.5 ${previewModalPlatform === "web"
                  ? "bg-white text-slate-950 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
                  }`}
              >
                <Globe className="h-3.5 w-3.5 text-blue-600" />
                <span>Web Based</span>
              </button>
              <button
                type="button"
                onClick={() => setPreviewModalPlatform("mobile")}
                className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-semibold transition-all flex items-center justify-center gap-1.5 ${previewModalPlatform === "mobile"
                  ? "bg-white text-slate-950 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
                  }`}
              >
                <Smartphone className="h-3.5 w-3.5 text-emerald-600" />
                <span>Mobile Based</span>
              </button>
              <button
                type="button"
                onClick={() => setPreviewModalPlatform("both")}
                className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-semibold transition-all flex items-center justify-center gap-1.5 ${previewModalPlatform === "both"
                  ? "bg-white text-slate-950 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
                  }`}
              >
                <Layers className="h-3.5 w-3.5 text-purple-600" />
                <span>Both (Web & App)</span>
              </button>
            </div>
          </DialogHeader>

          {/* Email Canvas */}
          <div className="p-6 bg-slate-100/70">
            <div className="rounded-2xl bg-white shadow-xl overflow-hidden border border-slate-200/80 max-w-lg mx-auto">
              {/* Email Envelope Metadata Header */}
              <div className="bg-slate-50/90 border-b border-slate-200/60 px-5 py-3 text-xs space-y-1">
                <div className="flex items-center gap-2">
                  <span className="w-14 text-slate-400 font-semibold uppercase text-[10px]">From:</span>
                  <span className="text-slate-700 font-mono text-[11px]">Lucid Platform &lt;notifications@workfloww.ai&gt;</span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="w-14 text-slate-400 font-semibold uppercase text-[10px]">To:</span>
                  <span className="text-slate-700 font-mono text-[11px]">monalika.goel@workfloww.ai</span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="w-14 text-slate-400 font-semibold uppercase text-[10px]">Subject:</span>
                  <span className="text-slate-900 font-semibold">Your account is ready - Welcome to the Lucid Platform</span>
                </div>
              </div>

              {/* Header Gradient */}
              <div className="bg-gradient-to-r from-[#0f766e] to-[#2563eb] text-white p-7">
                <h2 className="text-2xl font-bold tracking-tight">Your account is ready</h2>
                <p className="text-sm text-white/90 mt-1.5 font-normal">Welcome To The Lucid Platform.</p>
              </div>

              {/* Email Content Body */}
              <div className="p-7 space-y-4 text-slate-800 text-[14px] leading-relaxed">
                <p className="text-slate-900 font-medium">Hello Monalika,</p>
                <p className="text-slate-600">
                  Your account for <strong>{selectedCompany?.name || "Lucid"}</strong> has been created successfully.
                  {previewModalPlatform === "both" && " You can access your account via our web portal or mobile application."}
                </p>

                {/* Web Format */}
                {previewModalPlatform === "web" && (
                  <>
                    <div className="rounded-xl border border-slate-200 border-l-4 border-l-[#0f766e] bg-[#f8fafc] p-5 my-4 space-y-2">
                      <div className="font-bold text-slate-900 text-sm mb-3">Your login credentials</div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Platform:</span>
                        <span>Lucid</span>
                      </div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Web Portal:</span>
                        <a href={WEB_PORTAL_URL} target="_blank" rel="noopener noreferrer" className="text-blue-600 font-medium underline">
                          lucid.workfloww.ai
                        </a>
                      </div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Username:</span>
                        <span className="text-blue-600 font-medium underline">monalika.goel@workfloww.ai</span>
                      </div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Default Password:</span>
                        <span className="font-mono font-bold text-slate-900">workfloww@2025</span>
                      </div>
                      <p className="text-[11px] text-slate-500 pt-2 leading-normal">
                        Please log in using the above credentials. We recommend changing your password after your first login to ensure the security of your account.
                      </p>
                    </div>

                    <div className="pt-2">
                      <p className="text-xs text-slate-600 mb-2 font-medium">Access your account here:</p>
                      <a
                        href={WEB_PORTAL_URL}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-block px-6 py-2.5 bg-[#0f766e] text-white font-bold rounded-full text-xs shadow-sm hover:opacity-95 cursor-pointer no-underline transition-opacity"
                      >
                        Go to Login
                      </a>
                    </div>
                  </>
                )}

                {/* Mobile Format */}
                {previewModalPlatform === "mobile" && (
                  <>
                    <div className="rounded-xl border border-slate-200 border-l-4 border-l-[#0f766e] bg-[#f8fafc] p-5 my-4 space-y-2">
                      <div className="font-bold text-slate-900 text-sm mb-3">Your login credentials</div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Platform:</span>
                        <span>Lucid Mobile</span>
                      </div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Username:</span>
                        <span className="font-bold text-slate-900">+91 98765 43210</span>
                      </div>
                      <p className="text-[11px] text-slate-500 pt-2 leading-normal">
                        Please log in with OTP using your registered mobile number.
                      </p>
                    </div>

                    <div className="pt-2">
                      <p className="text-xs font-semibold text-slate-700 mb-2">Download Mobile App:</p>
                      <a
                        href={PLAYSTORE_APP_URL}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-block px-6 py-2.5 bg-[#0f766e] text-white font-bold rounded-full text-xs shadow-sm hover:opacity-95 cursor-pointer no-underline transition-opacity"
                      >
                        Get It On Google Play
                      </a>
                    </div>
                  </>
                )}

                {/* Both Format */}
                {previewModalPlatform === "both" && (
                  <>
                    {/* Web Box */}
                    <div className="rounded-xl border border-slate-200 border-l-4 border-l-[#0f766e] bg-[#f8fafc] p-5 my-3 space-y-2">
                      <div className="font-bold text-slate-900 text-sm mb-3">Web Portal Credentials</div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Platform:</span>
                        <span>Lucid Web</span>
                      </div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Web Portal:</span>
                        <a href={WEB_PORTAL_URL} target="_blank" rel="noopener noreferrer" className="text-blue-600 font-medium underline">
                          lucid.workfloww.ai
                        </a>
                      </div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Username:</span>
                        <span className="text-blue-600 font-medium underline">monalika.goel@workfloww.ai</span>
                      </div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Default Password:</span>
                        <span className="font-mono font-bold text-slate-900">workfloww@2025</span>
                      </div>
                      <p className="text-[11px] text-slate-500 pt-2 leading-normal">
                        Please log in using the above credentials. We recommend changing your password after your first login.
                      </p>
                      <div className="pt-2">
                        <a
                          href={WEB_PORTAL_URL}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-block px-5 py-2 bg-[#0f766e] text-white font-bold rounded-full text-xs shadow-sm hover:opacity-95 cursor-pointer no-underline transition-opacity"
                        >
                          Go to Login
                        </a>
                      </div>
                    </div>

                    {/* Mobile Box */}
                    <div className="rounded-xl border border-slate-200 border-l-4 border-l-[#2563eb] bg-[#f8fafc] p-5 my-3 space-y-2">
                      <div className="font-bold text-slate-900 text-sm mb-3">Mobile App Access</div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Platform:</span>
                        <span>Lucid Mobile</span>
                      </div>
                      <div className="text-xs text-slate-700 flex">
                        <span className="font-semibold text-slate-900 w-32">Username:</span>
                        <span className="font-bold text-slate-900">+91 98765 43210</span>
                      </div>
                      <p className="text-[11px] text-slate-500 pt-2 leading-normal">
                        Please log in with OTP using your registered mobile number.
                      </p>
                      <div className="pt-2">
                        <p className="text-xs font-semibold text-slate-700 mb-2">Download Mobile App:</p>
                        <a
                          href={PLAYSTORE_APP_URL}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-block px-5 py-2 bg-[#2563eb] text-white font-bold rounded-full text-xs shadow-sm hover:opacity-95 cursor-pointer no-underline transition-opacity"
                        >
                          Get It On Google Play
                        </a>
                      </div>
                    </div>
                  </>
                )}
              </div>

              {/* Footer */}
              <div className="p-4 bg-slate-50 border-t border-slate-100 text-center text-xs text-slate-400">
                This is an automated message from Lucid Platform.
              </div>
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {selectedCompany && (
        <VoiceCompanyAccessModal
          companyId={selectedCompany.company_id}
          companyName={selectedCompany.name || selectedCompany.company_id}
          isOpen={voiceAccessModalOpen}
          onClose={() => setVoiceAccessModalOpen(false)}
        />
      )}
    </div>
  )
}
