"use client"

import { useEffect, useState } from "react"
import { ChangePasswordDialog } from "@/components/profile/change-password-dialog"
import { PASSWORD_GATE_EVENT } from "@/lib/fetch-with-auth"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"

type GateState = { code: "PASSWORD_CHANGE_REQUIRED" | "PASSWORD_EXPIRED"; message?: string } | null

/**
 * Phase 3a/4: when the backend answers 403 PASSWORD_CHANGE_REQUIRED the account still holds a one-time password
 * and every API call except "change password" is blocked. This opens a dialog that cannot be dismissed until the
 * password is changed (then reloads so the blocked screen loads again). PASSWORD_EXPIRED means the one-time
 * password timed out; only an administrator can issue a new one, so the user is sent back to sign in.
 */
export function PasswordChangeGate() {
  const [gate, setGate] = useState<GateState>(null)

  useEffect(() => {
    const onGate = (e: Event) => {
      const detail = (e as CustomEvent).detail || {}
      setGate((prev) => prev ?? { code: detail.code, message: detail.message })
    }
    window.addEventListener(PASSWORD_GATE_EVENT, onGate)
    return () => window.removeEventListener(PASSWORD_GATE_EVENT, onGate)
  }, [])

  if (!gate) return null

  if (gate.code === "PASSWORD_EXPIRED") {
    return (
      <Dialog open onOpenChange={() => {}}>
        <DialogContent
          className="max-w-[420px] [&>button]:hidden"
          onInteractOutside={(e) => e.preventDefault()}
          onEscapeKeyDown={(e) => e.preventDefault()}
        >
          <DialogTitle>One-time password expired</DialogTitle>
          <DialogDescription>
            {gate.message || "Your one-time password has expired. Ask your administrator to send you a new one."}
          </DialogDescription>
          <Button
            onClick={() => window.dispatchEvent(new CustomEvent("lucid:auth:force-logout", { detail: { reason: "unauthorized" } }))}
            className="mt-2 bg-lucid text-white hover:bg-lucid/90"
          >
            Back to sign in
          </Button>
        </DialogContent>
      </Dialog>
    )
  }

  return (
    <ChangePasswordDialog
      required
      open
      onOpenChange={(open) => {
        if (!open) {
          setGate(null)
          window.location.reload()
        }
      }}
    />
  )
}
