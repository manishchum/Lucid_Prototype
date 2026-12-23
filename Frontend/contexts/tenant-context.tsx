"use client"

import type React from "react"
import { createContext, useContext, useEffect, useMemo, useState } from "react"
import { useAuth } from "@/contexts/auth-context"
import { sharedDataClient } from "@/lib/data-client"
import { fetchWithAuth } from "@/lib/fetch-with-auth"

const API_BASE = process.env.NEXT_PUBLIC_BACKEND_URL

type Company = {
  company_id: string
  name?: string
  domain?: string
  company_logo?: string
  subscription_tier?: string
  subscription_addons?: string[]
}

export type Tier = 'tier_1' | 'tier_2' | 'tier_3'
export type Addon =
  | 'lucid_studio'
  | 'lucid_studio_textual'
  | 'lucid_studio_podcast'
  | 'lucid_studio_video'
  | 'lucid_studio_video_slides'
  | 'lucid_studio_video_interactive'
  | 'lucid_studio_video_scorm'
  | 'interactive_video'
  | 'lucid_studio_mindmap'
  | 'lucid_studio_infographic'
  | 'lucid_studio_flashcard'
  | 'lucid_studio_flashcards'
  | 'chat_in_studio'
  | 'chat_in_studio_textual'
  | 'chat_in_studio_speech'
  | 'task_management'
  | 'task_management_textual'
  | 'task_management_image'
  | 'task_management_evaluation'
  | 'task_management_audio'
  | 'task_management_video'
  | 'baseline_assessment'
  | 'kpi'
  | 'role_play'
  | 'role_play_openai'
  | 'role_play_gemini'
  | 'sprintverse'
  | 'reports'
  | 'gamification'
  | 'voice_agent'
  | 'demo_multimodal_cap_2'
  | 'ai_coach'
  | 'coach'

// Feature constants - single source of truth for feature names
export const FEATURES = {
  LUCID_STUDIO: "lucidStudio",
  LUCID_STUDIO_TEXTUAL: "lucidStudioTextual",
  LUCID_STUDIO_PODCAST: "lucidStudioPodcast",
  LUCID_STUDIO_VIDEO: "lucidStudioVideo",
  LUCID_STUDIO_VIDEO_SLIDES: "lucidStudioVideoSlides",
  LUCID_STUDIO_VIDEO_INTERACTIVE: "lucidStudioVideoInteractive",
  LUCID_STUDIO_VIDEO_SCORM: "lucidStudioVideoScorm",
  INTERACTIVE_VIDEO: "interactiveVideo",
  LUCID_STUDIO_MINDMAP: "lucidStudioMindmap",
  LUCID_STUDIO_INFOGRAPHIC: "lucidStudioInfographic",
  LUCID_STUDIO_FLASHCARDS: "lucidstudioflashcards",
  CHAT_IN_STUDIO: "chatInStudio",
  CHAT_IN_STUDIO_TEXTUAL: "chatInStudioTextual",
  CHAT_IN_STUDIO_SPEECH: "chatInStudioSpeech",
  TASK_MANAGEMENT: "taskManagement",
  TASK_MANAGEMENT_TEXTUAL: "taskManagementTextual",
  TASK_MANAGEMENT_IMAGE: "taskManagementImage",
  TASK_MANAGEMENT_EVALUATION: "taskManagementEvaluation",
  TASK_MANAGEMENT_AUDIO: "taskManagementAudio",
  TASK_MANAGEMENT_VIDEO: "taskManagementVideo",
  BASELINE_ASSESSMENT: "baselineAssessment",
  KPI: "kpi",
  ROLE_PLAY: "rolePlay",
  REPORTS: "reports",
  SPRINTVERSE: "sprintverse",
  GAMIFICATION: "gamification",
  VOICE_AGENT: "voiceAgent",
  DEMO_MULTIMODAL_CAP_2: "demoMultimodalCap2",
  AI_COACH: "aiCoach",
} as const

export type FeatureName = typeof FEATURES[keyof typeof FEATURES]

// Feature to requirement mapping
const FEATURE_CONFIG: Record<FeatureName, { requiredAddons?: Addon[]; requiresAnyAddon?: boolean }> = {
  [FEATURES.LUCID_STUDIO]: { requiredAddons: ["lucid_studio"] },
  [FEATURES.LUCID_STUDIO_TEXTUAL]: { requiredAddons: ["lucid_studio_textual"] },
  [FEATURES.LUCID_STUDIO_PODCAST]: { requiredAddons: ["lucid_studio_podcast"] },
  [FEATURES.LUCID_STUDIO_VIDEO]: { requiredAddons: ["lucid_studio_video"] },
  [FEATURES.LUCID_STUDIO_VIDEO_SLIDES]: { requiredAddons: ["lucid_studio_video_slides"] },
  [FEATURES.LUCID_STUDIO_VIDEO_INTERACTIVE]: {
    requiredAddons: ["lucid_studio_video_interactive", "interactive_video"],
    requiresAnyAddon: true,
  },
  [FEATURES.INTERACTIVE_VIDEO]: {
    requiredAddons: ["interactive_video", "lucid_studio_video_interactive"],
    requiresAnyAddon: true,
  },
  [FEATURES.LUCID_STUDIO_VIDEO_SCORM]: {
  requiredAddons: ["lucid_studio_video_scorm"],
},
  [FEATURES.LUCID_STUDIO_MINDMAP]: { requiredAddons: ["lucid_studio_mindmap"] },
  [FEATURES.LUCID_STUDIO_INFOGRAPHIC]: { requiredAddons: ["lucid_studio_infographic"] },
  [FEATURES.LUCID_STUDIO_FLASHCARDS]: {
    requiredAddons: ["lucid_studio_flashcard", "lucid_studio_flashcards"],
    requiresAnyAddon: true,
  },
  [FEATURES.CHAT_IN_STUDIO]: { requiredAddons: ["chat_in_studio"] },
  [FEATURES.CHAT_IN_STUDIO_TEXTUAL]: { requiredAddons: ["chat_in_studio_textual"] },
  [FEATURES.CHAT_IN_STUDIO_SPEECH]: { requiredAddons: ["chat_in_studio_speech"] },
  [FEATURES.TASK_MANAGEMENT]: { requiredAddons: ["task_management"] },
  [FEATURES.TASK_MANAGEMENT_TEXTUAL]: { requiredAddons: ["task_management_textual"] },
  [FEATURES.TASK_MANAGEMENT_IMAGE]: { requiredAddons: ["task_management_image"] },
  [FEATURES.TASK_MANAGEMENT_EVALUATION]: { requiredAddons: ["task_management_evaluation"] },
  [FEATURES.TASK_MANAGEMENT_AUDIO]: { requiredAddons: ["task_management_audio"] },
  [FEATURES.TASK_MANAGEMENT_VIDEO]: { requiredAddons: ["task_management_video"] },
  [FEATURES.BASELINE_ASSESSMENT]: { requiredAddons: ["baseline_assessment"] },
  [FEATURES.KPI]: { requiredAddons: ["kpi"] },
  [FEATURES.ROLE_PLAY]: { requiredAddons: ["role_play"] },
  [FEATURES.REPORTS]: { requiredAddons : ["reports"]},
  [FEATURES.SPRINTVERSE]: {requiredAddons : ["sprintverse"]},
  [FEATURES.GAMIFICATION]: { requiredAddons: ["gamification"] },
  [FEATURES.VOICE_AGENT]: { requiredAddons: ["voice_agent"] },
  [FEATURES.DEMO_MULTIMODAL_CAP_2]: { requiredAddons: ["demo_multimodal_cap_2"] },
  [FEATURES.AI_COACH]: {
    requiredAddons: ["ai_coach", "coach"],
    requiresAnyAddon: true,
  },
}

// Tier hierarchy - which tiers can ACCESS each tier level
// To access tier_1 features: anyone (tier_1, tier_2, tier_3)
// To access tier_2 features: only tier_2 and tier_3
// To access tier_3 features: only tier_3
const TIER_ACCESS: Record<Tier, Tier[]> = {
  tier_1: ["tier_1", "tier_2", "tier_3"],  // All tiers can access tier_1
  tier_2: ["tier_2", "tier_3"],             // Only tier_2+ can access tier_2
  tier_3: ["tier_3"],                       // Only tier_3 can access tier_3
}

interface FeatureConfig {
  requiredTier?: Tier
  requiredAddons?: Addon[]
  requiresAnyAddon?: boolean
}

type TenantContextType = {
  activeCompanyId: string | null
  activeCompany: Company | null
  availableCompanies: Company[]
  loadingCompanies: boolean
  isDeveloperMode: boolean
  setActiveCompanyId: (companyId: string) => void | Promise<void>
  updateCompanyInContext?: (companyId: string, updates: Partial<Company>) => void
  addCompanyToContext?: (company: Company) => void
  refreshCompanies?: () => Promise<void>
  // Feature gating methods
  getAvailableTier: () => Tier | null
  getAvailableAddons: () => Addon[]
  isFeatureAvailable: (config: FeatureConfig) => boolean
  hasFeature: (featureName: FeatureName | string) => boolean
}

const TenantContext = createContext<TenantContextType>({
  activeCompanyId: null,
  activeCompany: null,
  availableCompanies: [],
  loadingCompanies: false,
  isDeveloperMode: false,
  setActiveCompanyId: () => {},
  getAvailableTier: () => null,
  getAvailableAddons: () => [],
  isFeatureAvailable: () => false,
  hasFeature: () => false,
})

export const useTenant = () => {
  const context = useContext(TenantContext)
  if (!context) {
    throw new Error("useTenant must be used within a TenantProvider")
  }
  return context
}

const normalizeRole = (value: string) => value.toLowerCase().replace(/[-_\s]/g, "")
const normalizeAddonKey = (value: string): Addon => {
  const normalized = String(value || "").trim().toLowerCase().replace(/[-\s]+/g, "_")

  if (normalized === "lucid_studio_flashcard" || normalized === "lucid_studio_flashcards") {
    return "lucid_studio_flashcards"
  }

  return normalized as Addon
}

const isAddon = (value: string): value is Addon => {
  return [
    "lucid_studio",
    "lucid_studio_textual",
    "lucid_studio_podcast",
    "lucid_studio_video",
    "lucid_studio_video_slides",
    "lucid_studio_video_interactive",
    "lucid_studio_video_scorm",
    "interactive_video",
    "lucid_studio_mindmap",
    "lucid_studio_infographic",
    "lucid_studio_flashcard",
    "lucid_studio_flashcards",
    "chat_in_studio",
    "chat_in_studio_textual",
    "chat_in_studio_speech",
    "task_management",
    "task_management_textual",
    "task_management_image",
    "task_management_evaluation",
    "task_management_audio",
    "task_management_video",
    "baseline_assessment",
    "kpi",
    "role_play",
    "reports",
    "sprintverse",
    "gamification",
    "voice_agent",
    "demo_multimodal_cap_2",
    "ai_coach",
    "coach",
  ].includes(value)
}

const deriveFrontendTier = (addons: Addon[]): Tier | null => {
  const current = new Set(addons)
  if (current.has("task_management")) return "tier_3"
  if (
    current.has("chat_in_studio") ||
    current.has("chat_in_studio_textual") ||
    current.has("chat_in_studio_speech")
  ) return "tier_2"
  if (
    current.has("lucid_studio") ||
    current.has("lucid_studio_textual") ||
    current.has("lucid_studio_podcast") ||
    current.has("lucid_studio_video") ||
    current.has("lucid_studio_video_slides") ||
    current.has("lucid_studio_video_interactive") ||
    current.has("interactive_video") ||
    current.has("lucid_studio_mindmap") ||
    current.has("lucid_studio_infographic") ||
    current.has("lucid_studio_flashcard") ||
    current.has("lucid_studio_flashcards") 
  ) return "tier_1"
  return null
}

export function TenantProvider({ children }: { children: React.ReactNode }) {
  const { userId, employeeData, userRoles, loading: authLoading, isDeveloper, initialTenantData } = useAuth()
  const [activeCompanyId, setActiveCompanyIdState] = useState<string | null>(null)
  const [availableCompanies, setAvailableCompanies] = useState<Company[]>([])
  const [loadingCompanies, setLoadingCompanies] = useState(false)

  const isDeveloperMode = useMemo(() => {
    if (isDeveloper) return true
    return userRoles.some((r) => normalizeRole(r) === "developer")
  }, [isDeveloper, userRoles])

  const storageKey = useMemo(() => {
    return userId ? `lucid:active-company:${userId}` : null
  }, [userId])

  useEffect(() => {
    let ignore = false

    const initializeTenant = async () => {
      if (authLoading) return

      if (!userId || !employeeData?.company_id) {
        setAvailableCompanies([])
        setActiveCompanyIdState(null)
        return
      }

      const bootstrapActive = initialTenantData?.activeCompany
      const fallbackCompany: Company = (bootstrapActive && bootstrapActive.company_id) ? bootstrapActive : {
        company_id: String(employeeData.company_id),
        name: employeeData.company_name || "My Company",
        company_logo: employeeData.company_logo || undefined,
        subscription_tier: employeeData.subscription_tier || undefined,
        subscription_addons: Array.isArray(employeeData.subscription_addons)
          ? employeeData.subscription_addons
          : undefined,
      }

      if (!isDeveloperMode) {
        setAvailableCompanies([fallbackCompany])
        setActiveCompanyIdState(fallbackCompany.company_id)
        return
      }

      // Fast-path: use availableCompanies already provided by consolidated /api/auth/me bootstrap
      const bootstrapCompanies = Array.isArray(initialTenantData?.availableCompanies) && initialTenantData.availableCompanies.length > 0
        ? initialTenantData.availableCompanies
        : null

      if (bootstrapCompanies) {
        const companies = bootstrapCompanies.filter((c: Company) => c?.company_id)
        const resolvedCompanies: Company[] = companies.length > 0 ? companies : [fallbackCompany]
        setAvailableCompanies(resolvedCompanies)
        const persisted = storageKey && typeof window !== "undefined"
          ? window.localStorage.getItem(storageKey)
          : null
        const persistedExists = persisted && resolvedCompanies.some((c) => c.company_id === persisted)
        const nextCompanyId = persistedExists
          ? persisted
          : resolvedCompanies[0]?.company_id || fallbackCompany.company_id
        setActiveCompanyIdState(nextCompanyId)

        // For developers, run background revalidation against /api/companies/ to pick up newly created companies
        if (isDeveloperMode) {
          fetchWithAuth(`${API_BASE}/api/companies/`)
            .then(async (res) => {
              if (res.ok) {
                const payload = await res.json()
                const rawList = payload?.companies || payload?.data?.companies || payload?.data || []
                const fresh = rawList.filter((c: Company) => c?.company_id && (c as any).is_company_active !== false)
                if (fresh.length > 0 && !ignore) {
                  setAvailableCompanies(fresh)
                }
              }
            })
            .catch(() => {})
        }
        return
      }

      setLoadingCompanies(true)
      try {
        const res = await fetchWithAuth(`${API_BASE}/api/companies/`)
        const payload = res.ok ? await res.json() : null
        // console.log(payload)
        const companies = (payload?.companies || payload?.data?.companies || []).filter((c: Company) => c?.company_id)
        const resolvedCompanies: Company[] = companies.length > 0 ? companies : [fallbackCompany]

        if (ignore) return

        setAvailableCompanies(resolvedCompanies)

        const persisted = storageKey && typeof window !== "undefined"
          ? window.localStorage.getItem(storageKey)
          : null

        const persistedExists = persisted && resolvedCompanies.some((c) => c.company_id === persisted)
        const nextCompanyId = persistedExists
          ? persisted
          : resolvedCompanies[0]?.company_id || fallbackCompany.company_id

        setActiveCompanyIdState(nextCompanyId)
      } catch {
        if (!ignore) {
          setAvailableCompanies([fallbackCompany])
          setActiveCompanyIdState(fallbackCompany.company_id)
        }
      } finally {
        if (!ignore) setLoadingCompanies(false)
      }
    }

    initializeTenant()

    return () => {
      ignore = true
    }
  }, [authLoading, userId, employeeData?.company_id, isDeveloperMode, storageKey, initialTenantData])

  useEffect(() => {
    if (!activeCompanyId || !isDeveloperMode || typeof window === "undefined") {
      return
    }
    if (storageKey) {
      window.localStorage.setItem(storageKey, activeCompanyId)
    }
    window.localStorage.setItem("lucid:active-company", activeCompanyId)
  }, [activeCompanyId, storageKey, isDeveloperMode])

  useEffect(() => {
    if (typeof window === "undefined") return

    const originalFetch = window.fetch.bind(window)

    window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
      if (!isDeveloperMode || !activeCompanyId) {
        return originalFetch(input, init)
      }

      const headers = new Headers(
        init?.headers || (input instanceof Request ? input.headers : undefined)
      )

      if (!headers.has("X-Company-ID")) {
        headers.set("X-Company-ID", activeCompanyId)
      }

      return originalFetch(input, { ...init, headers })
    }

    return () => {
      window.fetch = originalFetch
    }
  }, [isDeveloperMode, activeCompanyId])

  const setActiveCompanyId = async (companyId: string) => {
    if (!companyId) return
    if (!isDeveloperMode) return
    if (!availableCompanies.some((c) => c.company_id === companyId)) return

    if (typeof window !== "undefined") {
      if (storageKey) {
        window.localStorage.setItem(storageKey, companyId)
      }
      window.localStorage.setItem("lucid:active-company", companyId)
    }

    setActiveCompanyIdState((prev) => {
      if (prev === companyId) return prev
      sharedDataClient.clear()
      return companyId
    })

    // If switched company does not have full subscription_addons loaded, hydrate on-demand
    const target = availableCompanies.find((c) => c.company_id === companyId)
    if (target && !target.subscription_addons) {
      try {
        const res = await fetchWithAuth(`${API_BASE}/api/companies/${encodeURIComponent(companyId)}`)
        if (res.ok) {
          const payload = await res.json()
          const compData = payload?.data
          if (compData && Array.isArray(compData.subscription_addons)) {
            setAvailableCompanies((prev) =>
              prev.map((c) => (c.company_id === companyId ? { ...c, subscription_addons: compData.subscription_addons } : c))
            )
          }
        }
      } catch {}
    }
  }

  const activeCompany = useMemo(() => {
    if (!activeCompanyId) return null
    return availableCompanies.find((c) => c.company_id === activeCompanyId) || null
  }, [activeCompanyId, availableCompanies])

  // Feature gating helpers
  const getAvailableTier = () => {
    const derivedTier = deriveFrontendTier(getAvailableAddons())
    return derivedTier
  }

  const getAvailableAddons = () => {
    const subscriptionAddons = (activeCompany?.subscription_addons || [])
      .map((addon) => normalizeAddonKey(String(addon)))
      .filter((addon): addon is Addon => isAddon(addon))
    return Array.from(new Set(subscriptionAddons))
  }

  const isFeatureAvailable = (config: FeatureConfig) => {
    const currentTier = getAvailableTier()
    const currentAddons = getAvailableAddons()

    // Check tier requirement
    if (config.requiredTier) {
      if (!currentTier) return false
      const accessibleTiers = TIER_ACCESS[config.requiredTier]
      if (!accessibleTiers.includes(currentTier)) return false
    }

    // Check addon requirement
    if (config.requiredAddons && config.requiredAddons.length > 0) {
      if (config.requiresAnyAddon) {
        // Requires at least one of the specified addons
        return config.requiredAddons.some((addon) => currentAddons.includes(addon))
      } else {
        // Requires all specified addons
        return config.requiredAddons.every((addon) => currentAddons.includes(addon))
      }
    }

    return true
  }

  const hasFeature = (featureName: FeatureName | string) => {
    const config = FEATURE_CONFIG[featureName as FeatureName]
    if (!config) {
      console.warn(`Unknown feature: ${featureName}`)
      return false
    }
    return isFeatureAvailable(config)
  }

  const updateCompanyInContext = (companyId: string, updates: Partial<Company>) => {
    setAvailableCompanies((prev) =>
      prev.map((c) => (c.company_id === companyId ? { ...c, ...updates } : c))
    )
  }

  const addCompanyToContext = (newCompany: Company) => {
    if (!newCompany || !newCompany.company_id) return
    setAvailableCompanies((prev) => {
      const exists = prev.some((c) => c.company_id === newCompany.company_id)
      const next = exists
        ? prev.map((c) => (c.company_id === newCompany.company_id ? { ...c, ...newCompany } : c))
        : [newCompany, ...prev]
      return next
    })
  }

  const refreshCompanies = async () => {
    if (!isDeveloperMode) return
    try {
      const res = await fetchWithAuth(`${API_BASE}/api/companies/`)
      if (res.ok) {
        const payload = await res.json()
        const rawList = payload?.companies || payload?.data?.companies || payload?.data || []
        const fresh = rawList.filter((c: Company) => c?.company_id && (c as any).is_company_active !== false)
        if (fresh.length > 0) {
          setAvailableCompanies(fresh)
        }
      }
    } catch (e) {
      console.warn("[TenantContext] refreshCompanies failed:", e)
    }
  }

  return (
    <TenantContext.Provider
      value={{
        activeCompanyId,
        activeCompany,
        availableCompanies,
        loadingCompanies,
        isDeveloperMode,
        setActiveCompanyId,
        updateCompanyInContext,
        addCompanyToContext,
        refreshCompanies,
        getAvailableTier,
        getAvailableAddons,
        isFeatureAvailable,
        hasFeature,
      }}
    >
      {children}
    </TenantContext.Provider>
  )
}
