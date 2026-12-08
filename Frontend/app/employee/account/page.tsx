"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/contexts/auth-context";
import { useTenant } from "@/contexts/tenant-context";
import { fetchWithAuth } from "@/lib/fetch-with-auth";
import { Mail, Calendar, Building, Save, Edit3, Lock, LogOut, Briefcase, Phone, Users, Camera, Check } from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import { PRESET_AVATARS, resolveAvatar, resolveAvatarColor } from "@/lib/avatars";
import { ChangePasswordDialog } from "@/components/profile/change-password-dialog";
import { ProfileAvatar, ProfileCover } from "@/components/nav/profile-visuals";
import { useNavAccess } from "@/components/nav/use-nav-access";
import Link from "next/link";
import { Skeleton } from "@/components/ui/skeleton";

interface Employee {
  user_id: string;
  email: string;
  name: string | null;
  created_at: string;
  company_id: string | null;
  position: string | null;
  phone: string | null;
}

const API_URL = process.env.NEXT_PUBLIC_BACKEND_URL;

/** Placeholder with the same grid as the page, shown until the profile is ready. */
function ProfileSkeleton() {
  return (
    <div className="min-h-screen bg-slate-50/60" aria-busy="true" aria-label="Loading your profile">
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
          <div className="overflow-hidden rounded-[32px] border border-slate-200 bg-white p-2">
            <Skeleton className="h-[168px] rounded-[26px] sm:h-[200px]" />
            <div className="px-5 pb-7 sm:px-8">
              <Skeleton className="-mt-14 size-28 rounded-full border-[6px] border-white sm:-mt-16" />
              <div className="mt-3 flex items-center justify-between gap-4">
                <div className="flex items-center gap-3">
                  <Skeleton className="h-8 w-44" />
                  <Skeleton className="h-6 w-20 rounded-full" />
                </div>
                <Skeleton className="h-10 w-32 rounded-full" />
              </div>
              <div className="mt-7 border-t border-slate-100 pt-6">
                <Skeleton className="mb-4 h-5 w-40" />
                <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
                  {Array.from({ length: 5 }).map((_, i) => (
                    <div key={i} className="space-y-1.5 sm:[&:last-child:nth-child(odd)]:col-span-2">
                      <Skeleton className="h-3.5 w-24" />
                      <Skeleton className="h-11 w-full rounded-xl" />
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>

          <div className="flex flex-col gap-4">
            <div className="flex flex-1 flex-col gap-4 rounded-[26px] border border-slate-200 bg-white p-6 sm:p-7">
              <Skeleton className="h-5 w-44" />
              <Skeleton className="h-4 w-56" />
              <Skeleton className="h-20 w-full rounded-2xl" />
              <Skeleton className="h-20 w-full rounded-2xl" />
              <Skeleton className="h-20 w-full rounded-2xl" />
            </div>
            <Skeleton className="h-[84px] w-full rounded-2xl" />
            <Skeleton className="h-12 w-full rounded-2xl" />
          </div>
        </div>
      </div>
    </div>
  );
}

export default function AccountPage() {
  const { user, loading: authLoading, employeeData, refreshProfile, logout } = useAuth();
  const { activeCompany } = useTenant();
  const access = useNavAccess();
  const { toast } = useToast();
  const router = useRouter();

  // The profile comes straight from the auth context (already loaded for the sidebar);
  // only edits made on this page are kept locally.
  const [nameOverride, setNameOverride] = useState<string | null>(null);
  const employee: Employee | null = employeeData
    ? { ...(employeeData as Employee), name: nameOverride ?? (employeeData as Employee).name }
    : null;

  // Avatar shown right now (undefined = whatever the profile says); picked in edit mode, saved with the name
  const [avatarOverride, setAvatarOverride] = useState<string | null | undefined>(undefined);
  const [avatarDraft, setAvatarDraft] = useState<string | null>(null);

  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [nameDraft, setNameDraft] = useState("");

  const [showPasswordModal, setShowPasswordModal] = useState(false);

  useEffect(() => {
    if (!authLoading && !user) router.push("/login");
  }, [user, authLoading, router]);

  const currentAvatar: string | null = resolveAvatar(
    avatarOverride !== undefined ? avatarOverride : (employeeData as any)?.avatar_url,
    (employeeData as any)?.user_id,
  );

  const startEditing = () => {
    setNameDraft(employee?.name || "");
    setAvatarDraft(currentAvatar);
    setEditing(true);
  };

  const handleCancel = () => setEditing(false);

  // Name and avatar are edited together and sent in one request (only what changed).
  const handleSave = async () => {
    if (!employee) return;
    const name = nameDraft.trim();
    if (!name) {
      toast({ variant: "destructive", duration: 3000, title: "Name can’t be empty", description: "Please enter your full name." });
      return;
    }

    const changes: { name?: string; avatar_url?: string } = {};
    if (name !== (employee.name || "")) changes.name = name;
    if (avatarDraft && avatarDraft !== currentAvatar) changes.avatar_url = avatarDraft;
    if (!Object.keys(changes).length) {
      setEditing(false);
      return;
    }

    setSaving(true);
    try {
      const res = await fetchWithAuth(`${API_URL}/api/users/${encodeURIComponent(employee.user_id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(changes),
      });
      if (!res.ok) throw new Error(`Update failed: ${res.status}`);

      // Show the changes right away; sync the shared profile (sidebar etc.) in the background.
      if (changes.name) setNameOverride(changes.name);
      if (changes.avatar_url) setAvatarOverride(changes.avatar_url);
      setEditing(false);
      const what = changes.name && changes.avatar_url ? "Your name and avatar have been saved." : changes.name ? "Your name has been saved." : "Your avatar has been saved.";
      toast({ duration: 3000, title: "Profile updated", description: what });
      void refreshProfile().catch(() => {});
    } catch (error) {
      console.error("Update error:", error);
      toast({ variant: "destructive", duration: 3000, title: "Couldn’t save changes", description: "Something went wrong. Please try again." });
    } finally {
      setSaving(false);
    }
  };

  if (authLoading || !employee) {
    return <ProfileSkeleton />;
  }

  const displayName = employee.name || "User";
  const teamRaw = (employeeData as any)?.department ?? (employeeData as any)?.team_name ?? (employeeData as any)?.team;
  const team = typeof teamRaw === "string" && teamRaw.trim() ? teamRaw.trim() : null;
  const companyName = activeCompany?.name || (employeeData as any)?.company_name || "Not assigned";
  const memberSinceRaw = employee.created_at || (employeeData as any)?.hire_date;
  const memberSince = memberSinceRaw
    ? new Date(memberSinceRaw).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" })
    : "—";

  const handleLogout = async () => {
    await logout();
    router.push("/");
  };

  // Everything on the card except the name is read-only; each locked field shows a lock.
  const lockedFields: { label: string; value: string; icon: React.ElementType; note?: string }[] = [
    { label: "Email Address", value: employee?.email || "Not set", icon: Mail, note: "Email cannot be changed" },
    { label: "Phone Number", value: employee?.phone || "Not set", icon: Phone, note: "Phone number cannot be changed" },
    { label: "Position/Title", value: employee?.position || "Not set", icon: Briefcase },
    { label: "Company", value: companyName, icon: Building },
    ...(team ? [{ label: "Team", value: team, icon: Users }] : []),
    { label: "Member since", value: memberSince, icon: Calendar },
  ];

  return (
    <div className="min-h-screen bg-slate-50/60">
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
        {/* Profile card: the mini profile card at page scale, holding all personal info */}
        <section className="overflow-hidden rounded-[32px] border border-slate-200 bg-white p-2">
          <ProfileCover className="h-[168px] rounded-[26px] sm:h-[200px]" color={resolveAvatarColor(editing ? avatarDraft : currentAvatar, employee.user_id)} />

          <div className="relative px-5 pb-7 sm:px-8">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
              <div className="min-w-0 flex-1">
                <span className="relative -mt-14 block w-fit rounded-full bg-white p-1.5 sm:-mt-16">
                  <ProfileAvatar src={editing ? avatarDraft : currentAvatar} userId={employee.user_id} className="size-24 sm:size-28" />
                  {editing && (
                    <span className="absolute bottom-2 right-2 grid size-8 place-items-center rounded-full border-2 border-white bg-lucid text-white" aria-hidden>
                      <Camera className="size-4" />
                    </span>
                  )}
                </span>

                <div className="mt-3">
                  {editing ? (
                    <div className="max-w-sm space-y-1.5">
                      <Label htmlFor="name" className="text-[12.5px] font-medium text-slate-500">Full Name</Label>
                      <Input
                        id="name"
                        value={nameDraft}
                        onChange={(e) => setNameDraft(e.target.value)}
                        onKeyDown={(e) => e.key === "Enter" && handleSave()}
                        placeholder="Enter your full name"
                        className="h-11 rounded-xl focus-visible:ring-lucid"
                        autoFocus
                      />
                    </div>
                  ) : (
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <h1 className="truncate text-[28px] font-semibold tracking-tight text-slate-900">{displayName}</h1>
                      <span className="rounded-full bg-lucid-softer px-2.5 py-0.5 text-[12.5px] font-semibold text-lucid">
                        {access.roleLabel}
                      </span>
                    </div>
                  )}
                </div>
              </div>

              <div className="shrink-0">
                {!editing ? (
                  <Button onClick={startEditing} variant="outline" className="rounded-full">
                    <Edit3 className="mr-2 size-4" />
                    Edit Profile
                  </Button>
                ) : (
                  <div className="flex gap-2">
                    <Button onClick={handleCancel} variant="outline" disabled={saving} className="rounded-full">
                      Cancel
                    </Button>
                    <Button onClick={handleSave} disabled={saving} className="rounded-full bg-lucid text-white hover:bg-lucid/90">
                      <Save className="mr-2 size-4" />
                      {saving ? "Saving..." : "Save Changes"}
                    </Button>
                  </div>
                )}
              </div>
            </div>

            {editing && (
              <div className="mt-6 rounded-2xl bg-slate-50 p-4">
                <p className="text-[13px] font-medium text-slate-700">Choose your avatar</p>
                {PRESET_AVATARS.length ? (
                  <div className="mt-3 grid max-h-52 grid-cols-5 gap-2.5 overflow-y-auto p-1 sm:grid-cols-8" role="radiogroup" aria-label="Avatars">
                    {PRESET_AVATARS.map((a) => {
                      const selected = avatarDraft === a.src;
                      return (
                        <button
                          key={a.id}
                          type="button"
                          role="radio"
                          aria-checked={selected}
                          aria-label={a.label}
                          onClick={() => setAvatarDraft(a.src)}
                          className={`relative aspect-square rounded-full p-0.5 outline-none transition ${selected ? "ring-2 ring-lucid" : "ring-1 ring-transparent hover:ring-slate-300"} focus-visible:ring-2 focus-visible:ring-lucid`}
                        >
                          <ProfileAvatar src={a.src} className="size-full" />
                          {selected && (
                            <span className="absolute -right-0.5 -top-0.5 grid size-5 place-items-center rounded-full bg-lucid text-white">
                              <Check className="size-3" />
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                ) : (
                  <p className="mt-2 text-[13px] text-slate-500">No avatars are available yet.</p>
                )}
              </div>
            )}

            <div className="mt-7 border-t border-slate-100 pt-6">
              <div className="mb-4 flex items-center justify-between">
                <h2 className="text-[15px] font-semibold text-slate-900">Personal Information</h2>
                <span className="flex items-center gap-1.5 text-[12.5px] text-slate-400">
                  <Lock className="size-3.5" />
                  Locked fields can’t be edited
                </span>
              </div>

              <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
                {lockedFields.map(({ label, value, icon: Icon, note }) => (
                  <div key={label} className="space-y-1.5 sm:[&:last-child:nth-child(odd)]:col-span-2">
                    <p className="text-[12.5px] font-medium text-slate-500">{label}</p>
                    <div
                      aria-readonly="true"
                      title="This field is locked"
                      className="flex min-h-11 cursor-not-allowed select-none items-center gap-2.5 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-3.5 py-2.5 text-[14.5px] text-slate-500"
                    >
                      <Icon className="size-4 shrink-0 text-slate-400" />
                      <span className="min-w-0 flex-1 truncate">{value}</span>
                      <Lock className="size-3.5 shrink-0 text-slate-400" aria-label="Locked" />
                    </div>
                    {note && <p className="text-xs text-slate-400">{note}</p>}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>

        {/* Right column: account information, then log out */}
        <div className="flex flex-col gap-4">
        <section className="space-y-4 rounded-[26px] border border-slate-200 bg-white p-6 sm:p-7">
          <div>
            <h2 className="text-[17px] font-semibold text-slate-900">Account Information</h2>
            <p className="mt-0.5 text-[13.5px] text-slate-500">Additional account details and settings</p>
          </div>

          <div className="flex items-center justify-between gap-3 rounded-2xl bg-slate-50 p-4">
            <div>
              <h3 className="text-[14.5px] font-semibold text-slate-900">Account Status</h3>
              <p className="mt-0.5 text-[13px] text-slate-600">Your account is active and in good standing</p>
            </div>
            <span className="shrink-0 rounded-full bg-green-100 px-3 py-1 text-[13px] font-semibold text-green-800">
              Active
            </span>
          </div>

          <div className="flex items-center justify-between gap-3 rounded-2xl bg-slate-50 p-4">
            <div>
              <h3 className="flex items-center gap-2 text-[14.5px] font-semibold text-slate-900">
                <Lock className="size-4" />
                Password
              </h3>
              <p className="mt-0.5 text-[13px] text-slate-600">Change your account password</p>
            </div>
            <Button onClick={() => setShowPasswordModal(true)} variant="outline" className="shrink-0 rounded-full">
              Change Password
            </Button>
          </div>

          <div className="rounded-2xl bg-amber-50 p-4">
            <h3 className="text-[14.5px] font-semibold text-amber-800">Need Help?</h3>
            <p className="mt-1 text-[13px] text-amber-700">
              Contact your administrator if you need to update your email address or company information.
            </p>
          </div>
        </section>

        {/* Footer card (shown on this page only) */}
        <div className="flex flex-col items-center gap-2.5 rounded-2xl border border-slate-200 bg-white px-4 py-4 text-center">
          <div className="flex items-center gap-2.5">
            <img
              src="/images/icons/Black%20Logo%20without%20Name.jpg"
              alt="Lucid logo"
              className="size-5 rounded object-contain"
            />
            <span className="whitespace-nowrap text-[13px] font-medium text-slate-600">
              2026 Lucid<span className="mx-1 text-slate-400">·</span>Powered by workfloww.ai
            </span>
          </div>
          <Link href="/privacy-policy" className="text-xs font-medium text-slate-500 transition-colors hover:text-slate-800">
            Privacy Policy
          </Link>
        </div>

        <button
          type="button"
          onClick={handleLogout}
          className="flex h-12 w-full items-center justify-center gap-2 rounded-2xl bg-red-500 text-[14.5px] font-semibold text-white outline-none transition-colors hover:bg-red-600 focus-visible:ring-2 focus-visible:ring-red-300"
        >
          <LogOut className="size-[18px] stroke-[1.7]" />
          Log out
        </button>
        </div>
        </div>

        <ChangePasswordDialog open={showPasswordModal} onOpenChange={setShowPasswordModal} />
      </div>
    </div>
  );
}
