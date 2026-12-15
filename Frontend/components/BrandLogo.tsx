"use client"

import React, { useState } from "react"
import Link from "next/link"
import type { TenantBranding } from "@/lib/tenant"

interface BrandLogoProps {
  branding?: TenantBranding | null
  className?: string
  linkHref?: string
}

export default function BrandLogo({
  branding = null,
  className = "",
  linkHref = "/",
}: BrandLogoProps) {
  const [imgError, setImgError] = useState(false)

  if (branding) {
    const logoUrl = branding.logoUrl?.trim()
    if (logoUrl && !imgError) {
      return (
        <Link href={linkHref} className={`flex items-center gap-2.5 group w-fit ${className}`}>
          <div className="relative h-16 sm:h-20 md:h-24 w-auto flex-shrink-0 flex items-center">
            <img
              src={logoUrl}
              alt={`${branding.name} Logo`}
              onError={() => setImgError(true)}
              className="h-full w-auto object-contain"
            />
          </div>
        </Link>
      )
    }

    return (
      <Link href={linkHref} className={`flex items-center gap-2.5 group w-fit ${className}`}>
        <div className="flex flex-col leading-none">
          <span className="text-[18px] sm:text-[19px] font-bold text-[#0F172A] tracking-[-0.02em]">
            {branding.name}
          </span>
          <span className="text-[11px] sm:text-[11.5px] text-slate-500 font-normal mt-0.5 tracking-tight">
            by workfloww.ai
          </span>
        </div>
      </Link>
    )
  }

  // Default Lucid Logo
  return (
    <Link href={linkHref} className={`flex items-center gap-2.5 group w-fit ${className}`}>
      <div className="relative w-7 h-7 sm:w-8 sm:h-8 flex-shrink-0">
        <img
          src="/images/icons/logo-2.png"
          alt="Lucid Logo"
          className="w-full h-full object-contain mix-blend-multiply"
        />
      </div>
      <div className="flex flex-col leading-none">
        <span className="text-[18px] sm:text-[19px] font-bold text-[#0F172A] tracking-[-0.02em]">
          Lucid
        </span>
        <span className="text-[11px] sm:text-[11.5px] text-slate-500 font-normal mt-0.5 tracking-tight">
          by workfloww.ai
        </span>
      </div>
    </Link>
  )
}
