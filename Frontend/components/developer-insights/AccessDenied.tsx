import { ShieldCheck } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"

export function accessDeniedText(code: string | null | undefined): string {
  switch (code) {
    case "not_developer": return "Your account does not have permission to open this page. Ask the tech team to give you the Developer role."
    case "email_unverified": return "Please verify your email address, then open this page again."
    case "not_internal_domain": return "This page is for our own team's accounts only. Please sign in with your work account."
    default: return "This page is only for authorised members of our team."
  }
}

/** Pulls detail.code out of a 403 body such as {detail:{code,message}}; null when absent or malformed. */
export function extractDeniedCode(body: unknown): string | null {
  if (!body || typeof body !== "object") return null
  const detail = (body as { detail?: unknown }).detail
  if (detail && typeof detail === "object") {
    const code = (detail as { code?: unknown }).code
    if (typeof code === "string") return code
  }
  return null
}

export function AccessDenied({ code, onHome }: { code?: string | null; onHome: () => void }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <Card className="w-full max-w-lg border-slate-200 shadow-lg">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-slate-900">
            <ShieldCheck className="h-5 w-5 text-slate-700" />
            Access denied
          </CardTitle>
          <CardDescription>{accessDeniedText(code)}</CardDescription>
        </CardHeader>
        <CardContent>
          <Button onClick={onHome} className="w-full">Go back</Button>
        </CardContent>
      </Card>
    </div>
  )
}
