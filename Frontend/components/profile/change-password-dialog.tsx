"use client";

import { useMemo, useState } from "react";
import { AlertCircle, Check, CheckCircle2, Eye, EyeOff, KeyRound, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { fetchWithAuth } from "@/lib/fetch-with-auth";
import { cn } from "@/lib/utils";

const API_URL = process.env.NEXT_PUBLIC_BACKEND_URL;
const MIN_LENGTH = 6;

const STRENGTH = [
  { label: "Too short", bar: "bg-slate-200", text: "text-slate-400" },
  { label: "Weak", bar: "bg-red-500", text: "text-red-600" },
  { label: "Fair", bar: "bg-amber-500", text: "text-amber-600" },
  { label: "Good", bar: "bg-lime-500", text: "text-lime-600" },
  { label: "Strong", bar: "bg-green-500", text: "text-green-600" },
];

function strengthOf(pw: string): number {
  if (pw.length < MIN_LENGTH) return 0;
  const points =
    1 + // meets the minimum
    (pw.length >= 10 ? 1 : 0) +
    (/[a-z]/.test(pw) && /[A-Z]/.test(pw) ? 1 : 0) +
    (/\d/.test(pw) ? 1 : 0) +
    (/[^A-Za-z0-9]/.test(pw) ? 1 : 0);
  return Math.min(4, Math.max(1, points - 1));
}

function PasswordField({
  id, label, value, onChange, show, onToggle, placeholder, autoComplete, autoFocus, onEnter,
}: {
  id: string; label: string; value: string; onChange: (v: string) => void; show: boolean; onToggle: () => void;
  placeholder: string; autoComplete: string; autoFocus?: boolean; onEnter: () => void;
}) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id} className="text-[13px] font-medium text-slate-700">{label}</Label>
      <div className="relative">
        <Input
          id={id}
          type={show ? "text" : "password"}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && onEnter()}
          placeholder={placeholder}
          autoComplete={autoComplete}
          autoFocus={autoFocus}
          className="h-11 rounded-xl pr-11 focus-visible:ring-lucid"
        />
        <button
          type="button"
          onClick={onToggle}
          aria-label={show ? "Hide password" : "Show password"}
          className="absolute right-1.5 top-1/2 grid size-8 -translate-y-1/2 place-items-center rounded-lg text-slate-400 outline-none transition-colors hover:bg-slate-100 hover:text-slate-600 focus-visible:ring-2 focus-visible:ring-lucid"
        >
          {show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
        </button>
      </div>
    </div>
  );
}

export function ChangePasswordDialog({ open, onOpenChange, required = false }: { open: boolean; onOpenChange: (open: boolean) => void; required?: boolean }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [show, setShow] = useState({ current: false, next: false, confirm: false });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [done, setDone] = useState(false);

  const strength = useMemo(() => strengthOf(next), [next]);
  const matches = confirm.length > 0 && confirm === next;
  const ready = current.length > 0 && next.length >= MIN_LENGTH && matches;

  const reset = () => {
    setCurrent(""); setNext(""); setConfirm(""); setError(""); setDone(false); setLoading(false);
    setShow({ current: false, next: false, confirm: false });
  };

  const handleOpenChange = (value: boolean) => {
    if (loading) return;
    // required: the account holds a one-time password, so the dialog can only close once the change succeeded.
    if (required && !value && !done) return;
    onOpenChange(value);
    if (!value) reset();
  };

  const submit = async () => {
    if (loading) return;
    if (!current.trim()) return setError("Enter your current password.");
    if (next.length < MIN_LENGTH) return setError(`Your new password needs at least ${MIN_LENGTH} characters.`);
    if (next !== confirm) return setError("The new passwords don’t match.");
    if (next === current) return setError("Choose a password different from your current one.");

    setLoading(true);
    setError("");
    try {
      // One request: the backend verifies the current password and applies the new one.
      const res = await fetchWithAuth(`${API_URL}/api/change-password`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ current_password: current, new_password: next }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) setDone(true);
      else if (res.status === 401) setError("Your current password is incorrect.");
      else setError(data.error || "We couldn’t change your password. Please try again.");
    } catch {
      setError("Something went wrong. Please check your connection and try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        className={cn("max-w-[420px] gap-0 rounded-3xl p-0", required && !done && "[&>button]:hidden")}
        onInteractOutside={required && !done ? (e) => e.preventDefault() : undefined}
        onEscapeKeyDown={required && !done ? (e) => e.preventDefault() : undefined}
      >
        {done ? (
          <div className="flex flex-col items-center px-7 pb-7 pt-9 text-center">
            <span className="grid size-14 place-items-center rounded-full bg-green-100 text-green-600">
              <CheckCircle2 className="size-8" />
            </span>
            <DialogTitle className="mt-4 text-[19px] font-semibold text-slate-900">Password updated</DialogTitle>
            <DialogDescription className="mt-1.5 text-[14px] text-slate-500">
              Your password has been changed. Other devices will be asked to sign in again.
            </DialogDescription>
            <Button onClick={() => handleOpenChange(false)} className="mt-6 h-11 w-full rounded-xl bg-lucid text-white hover:bg-lucid/90">
              Done
            </Button>
          </div>
        ) : (
          <>
            <DialogHeader className="items-start space-y-0 px-7 pb-2 pt-7 text-left">
              <span className="grid size-11 place-items-center rounded-2xl bg-lucid-softer text-lucid">
                <KeyRound className="size-5" />
              </span>
              <DialogTitle className="pt-3 text-[19px] font-semibold text-slate-900">Change password</DialogTitle>
              <DialogDescription className="text-[14px] text-slate-500">
                {required
                  ? "You signed in with a one-time password. Choose your own password to continue."
                  : "Use a password you don’t use anywhere else."}
              </DialogDescription>
            </DialogHeader>

            <div className="space-y-4 px-7 pb-2 pt-3">
              <PasswordField
                id="current-password" label="Current password" value={current}
                onChange={(v) => { setCurrent(v); setError(""); }}
                show={show.current} onToggle={() => setShow((s) => ({ ...s, current: !s.current }))}
                placeholder="Enter current password" autoComplete="current-password" autoFocus onEnter={submit}
              />

              <div className="space-y-2">
                <PasswordField
                  id="new-password" label="New password" value={next}
                  onChange={(v) => { setNext(v); setError(""); }}
                  show={show.next} onToggle={() => setShow((s) => ({ ...s, next: !s.next }))}
                  placeholder={`At least ${MIN_LENGTH} characters`} autoComplete="new-password" onEnter={submit}
                />
                <div aria-live="polite">
                  <div className="flex gap-1.5" aria-hidden>
                    {[1, 2, 3, 4].map((seg) => (
                      <span
                        key={seg}
                        className={cn("h-1.5 flex-1 rounded-full transition-colors", next && seg <= strength ? STRENGTH[strength].bar : "bg-slate-200")}
                      />
                    ))}
                  </div>
                  <p className={cn("mt-1.5 text-[12.5px]", next ? STRENGTH[strength].text : "text-slate-400")}>
                    {next ? STRENGTH[strength].label : "Mix upper and lower case, numbers and symbols for a stronger password."}
                  </p>
                </div>
              </div>

              <div className="space-y-1.5">
                <PasswordField
                  id="confirm-password" label="Confirm new password" value={confirm}
                  onChange={(v) => { setConfirm(v); setError(""); }}
                  show={show.confirm} onToggle={() => setShow((s) => ({ ...s, confirm: !s.confirm }))}
                  placeholder="Re-enter new password" autoComplete="new-password" onEnter={submit}
                />
                {confirm.length > 0 && (
                  <p className={cn("flex items-center gap-1.5 text-[12.5px]", matches ? "text-green-600" : "text-slate-400")}>
                    {matches ? <Check className="size-3.5" /> : <AlertCircle className="size-3.5" />}
                    {matches ? "Passwords match" : "Passwords don’t match yet"}
                  </p>
                )}
              </div>

              {error && (
                <div role="alert" className="flex items-start gap-2 rounded-xl bg-red-50 px-3.5 py-2.5 text-[13.5px] text-red-700">
                  <AlertCircle className="mt-0.5 size-4 shrink-0" />
                  {error}
                </div>
              )}
            </div>

            <div className="flex gap-2.5 px-7 pb-7 pt-5">
              <Button
                variant="outline"
                onClick={() => required
                  ? window.dispatchEvent(new CustomEvent("lucid:auth:force-logout", { detail: { reason: "unauthorized" } }))
                  : handleOpenChange(false)}
                disabled={loading}
                className="h-11 flex-1 rounded-xl"
              >
                {required ? "Sign out" : "Cancel"}
              </Button>
              <Button onClick={submit} disabled={loading || !ready} className="h-11 flex-1 rounded-xl bg-lucid text-white hover:bg-lucid/90">
                {loading ? (<><Loader2 className="mr-2 size-4 animate-spin" />Updating…</>) : "Update password"}
              </Button>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
