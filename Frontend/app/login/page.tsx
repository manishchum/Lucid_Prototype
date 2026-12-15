import { Suspense } from "react"
import { headers } from "next/headers"
import LoginContent from "@/components/auth/LoginContent"
import { extractSubdomain } from "@/lib/tenant"
import { getTenantBranding } from "@/lib/tenant-server"
import { LoadingProgress } from "@/components/LoadingProgress"

export default async function LoginPage({
  searchParams,
}: {
  searchParams?: Promise<{ [key: string]: string | string[] | undefined }>
}) {
  const headerList = await headers()
  const host = headerList.get("host") || ""
  const resolvedParams = searchParams ? await searchParams : {}

  const urlSearchParams = new URLSearchParams()
  if (typeof resolvedParams.tenant === "string") urlSearchParams.set("tenant", resolvedParams.tenant)
  if (typeof resolvedParams.brand === "string") urlSearchParams.set("brand", resolvedParams.brand)

  const subdomain = extractSubdomain(host, urlSearchParams)
  const branding = await getTenantBranding(subdomain)

  return (
    <Suspense fallback={<LoadingProgress label="Loading your dashboard" />}>
      <LoginContent initialBranding={branding} />
    </Suspense>
  )
}
