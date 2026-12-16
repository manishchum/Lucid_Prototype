import { headers } from "next/headers"
import { Suspense } from "react"
import LandingContent from "@/components/landing/LandingContent"
import { extractSubdomain } from "@/lib/tenant"
import { getTenantBranding } from "@/lib/tenant-server"
import { LoadingProgress } from "@/components/LoadingProgress"

export default async function RootPage({
  searchParams,
}: {
  searchParams?: Promise<{ [key: string]: string | string[] | undefined }>
}) {
  const headerList = await headers()
  const host = headerList.get("host") || ""
  const resolvedParams = searchParams ? await searchParams : {}

  let devSearchParams: URLSearchParams | null = null
  if (process.env.NODE_ENV !== "production") {
    devSearchParams = new URLSearchParams()
    if (typeof resolvedParams.tenant === "string") devSearchParams.set("tenant", resolvedParams.tenant)
    if (typeof resolvedParams.brand === "string") devSearchParams.set("brand", resolvedParams.brand)
  }

  const subdomain = extractSubdomain(host, devSearchParams)
  const branding = await getTenantBranding(subdomain)

  return (
    <Suspense fallback={<LoadingProgress label="Loading dashboard" />}>
      <LandingContent initialBranding={branding} />
    </Suspense>
  )
}
