"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Building2,
  Check,
  Copy,
  Folder,
  FileText,
  Link2,
  Loader2,
  Lock,
  Search,
  ShieldCheck,
  Users,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import type { FunctionOption } from "./ContentModals";

export type ShareTarget =
  | { kind: "folder"; categoryId: string; name: string; fileCount?: number }
  | { kind: "files"; itemIds: string[]; title: string };

/** The folder whose access rules govern the shared content. */
export type ShareAccessFolder = {
  id: string;
  name: string;
  restricted: boolean;
  /** Only known to managers/admins. */
  functionIds: string[];
};

interface ShareAccessModalProps {
  target: ShareTarget | null;
  onClose: () => void;
  /** null when the files span several folders (access can't be shown as one rule). */
  folder: ShareAccessFolder | null;
  /** Managers/admins can change who has access. */
  canManage: boolean;
  functions: FunctionOption[];
  /** Creates (or reuses) the link and resolves with its URL, or null after showing an error. */
  onCreateLink: (target: ShareTarget) => Promise<string | null>;
  /** Saves the folder's function list ([] = everyone). Resolves true on success. */
  onSaveAccess: (categoryId: string, functionIds: string[]) => Promise<boolean>;
}

type Mode = "everyone" | "specific";

const sameSet = (a: string[], b: string[]) =>
  a.length === b.length && a.every((x) => b.includes(x));

export function ShareAccessModal({
  target,
  onClose,
  folder,
  canManage,
  functions,
  onCreateLink,
  onSaveAccess,
}: ShareAccessModalProps) {
  const [url, setUrl] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [copied, setCopied] = useState(false);
  const [mode, setMode] = useState<Mode>("everyone");
  const [ids, setIds] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const copiedTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const targetKey = target
    ? target.kind === "folder"
      ? `folder:${target.categoryId}`
      : `files:${target.itemIds.join(",")}`
    : null;

  const baseMode: Mode = folder?.restricted ? "specific" : "everyone";
  const baseIds = useMemo(() => folder?.functionIds ?? [], [folder]);

  // Start fresh whenever a different thing is shared.
  useEffect(() => {
    setUrl(null);
    setCopied(false);
    setQuery("");
    setMode(baseMode);
    setIds(baseIds);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [targetKey]);

  useEffect(
    () => () => {
      if (copiedTimer.current) clearTimeout(copiedTimer.current);
    },
    []
  );

  const dirty =
    canManage &&
    folder !== null &&
    (mode !== baseMode || (mode === "specific" && !sameSet(ids, baseIds)));
  const needsFunction = mode === "specific" && ids.length === 0;

  const handleCopy = async () => {
    if (!target || creating) return;
    let link = url;
    if (!link) {
      setCreating(true);
      link = await onCreateLink(target);
      setCreating(false);
      if (!link) return;
      setUrl(link);
    }
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      if (copiedTimer.current) clearTimeout(copiedTimer.current);
      copiedTimer.current = setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard blocked (insecure context): select the link so Ctrl/Cmd+C works.
      requestAnimationFrame(() => inputRef.current?.select());
    }
  };

  const handleSave = async () => {
    if (!folder || !dirty || needsFunction) return;
    setSaving(true);
    await onSaveAccess(folder.id, mode === "everyone" ? [] : ids);
    setSaving(false);
  };

  const toggleFn = (id: string, checked: boolean) =>
    setIds((prev) => (checked ? [...prev, id] : prev.filter((x) => x !== id)));

  const filteredFunctions = functions.filter((f) =>
    f.function_name.toLowerCase().includes(query.trim().toLowerCase())
  );

  const isFolder = target?.kind === "folder";
  const title = target ? (target.kind === "folder" ? target.name : target.title) : "";
  const subtitle = !target
    ? ""
    : target.kind === "folder"
    ? `Folder${typeof target.fileCount === "number" ? ` · ${target.fileCount} file${target.fileCount !== 1 ? "s" : ""}` : ""}`
    : target.itemIds.length === 1
    ? "File"
    : "One link for all selected files";

  const restrictedNow = baseMode === "specific";

  return (
    <Dialog open={Boolean(target)} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="sm:max-w-lg rounded-[28px] p-0 border-slate-200 gap-0 overflow-hidden">
        <DialogHeader className="px-5 pt-5 pb-4 text-left">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-2xl bg-blue-50 text-blue-600 flex items-center justify-center shrink-0">
              {isFolder ? (
                <Folder className="w-5 h-5" strokeWidth={1.75} />
              ) : (
                <FileText className="w-5 h-5" strokeWidth={1.75} />
              )}
            </div>
            <div className="min-w-0">
              <DialogTitle className="text-base font-bold text-slate-900 truncate pr-6">
                {target?.kind === "files" && target.itemIds.length > 1 ? (
                  <>Share {title}</>
                ) : (
                  <>Share &ldquo;{title}&rdquo;</>
                )}
              </DialogTitle>
              <DialogDescription className="text-xs text-slate-500">
                {subtitle}
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        <div className="px-5 pb-5 space-y-5 max-h-[70vh] overflow-y-auto">
          {/* ───────── Link ───────── */}
          <section aria-labelledby="share-link-heading" className="space-y-2">
            <h3
              id="share-link-heading"
              className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-500"
            >
              <Link2 className="w-3.5 h-3.5" /> Link
            </h3>
            <div className="rounded-2xl border border-slate-200 bg-slate-50/60 p-3 space-y-3">
              {url && (
                <Input
                  ref={inputRef}
                  readOnly
                  value={url}
                  onFocus={(e) => e.currentTarget.select()}
                  aria-label="Share link"
                  className="h-9 rounded-xl bg-white border-slate-200 text-xs text-slate-600"
                />
              )}
              <div className="flex items-center gap-3">
                <p className="flex-1 text-xs text-slate-500 leading-relaxed">
                  Anyone in your company who has access can open this after logging in.
                  {restrictedNow &&
                    " People outside the allowed functions will see “You don’t have access”."}
                </p>
                <Button
                  type="button"
                  onClick={handleCopy}
                  disabled={creating}
                  className="rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-semibold gap-1.5 shrink-0"
                >
                  {creating ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : copied ? (
                    <Check className="w-4 h-4" />
                  ) : (
                    <Copy className="w-4 h-4" />
                  )}
                  {copied ? "Copied" : "Copy link"}
                </Button>
              </div>
              <span className="sr-only" role="status" aria-live="polite">
                {copied ? "Link copied to clipboard" : ""}
              </span>
            </div>
          </section>

          {/* ───────── Access ───────── */}
          <section aria-labelledby="share-access-heading" className="space-y-2">
            <h3
              id="share-access-heading"
              className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-500"
            >
              <ShieldCheck className="w-3.5 h-3.5" /> Who has access
            </h3>

            {folder === null ? (
              <p className="rounded-2xl border border-slate-200 p-3 text-xs text-slate-500">
                These files are in different folders, so each follows its own folder&rsquo;s access.
              </p>
            ) : !canManage ? (
              <div className="rounded-2xl border border-slate-200 p-3 flex items-start gap-3">
                <div className="w-8 h-8 rounded-xl bg-slate-100 text-slate-500 flex items-center justify-center shrink-0">
                  {restrictedNow ? (
                    <Lock className="w-4 h-4" />
                  ) : (
                    <Building2 className="w-4 h-4" />
                  )}
                </div>
                <div className="text-xs text-slate-500 leading-relaxed">
                  <p className="text-sm font-semibold text-slate-800">
                    {restrictedNow ? "Specific functions" : "Everyone in your company"}
                  </p>
                  {restrictedNow
                    ? `Limited to certain functions in “${folder.name}”. Contact a manager to change this.`
                    : `“${folder.name}” is open to your whole company.`}
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                {!isFolder && (
                  <p className="text-xs text-slate-500">
                    Files follow the access of their folder, &ldquo;{folder.name}&rdquo;.
                    Changes here apply to every file in it.
                  </p>
                )}
                <div role="radiogroup" aria-label="Who can open" className="grid grid-cols-2 gap-2">
                  {(
                    [
                      { value: "everyone", label: "Everyone", hint: "Whole company", Icon: Building2 },
                      { value: "specific", label: "Specific functions", hint: "Choose below", Icon: Users },
                    ] as const
                  ).map(({ value, label, hint, Icon }) => {
                    const active = mode === value;
                    return (
                      <button
                        key={value}
                        type="button"
                        role="radio"
                        aria-checked={active}
                        onClick={() => setMode(value)}
                        className={`text-left rounded-2xl border p-3 transition-colors outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 ${
                          active
                            ? "border-blue-500 bg-blue-50/60"
                            : "border-slate-200 hover:bg-slate-50"
                        }`}
                      >
                        <Icon
                          className={`w-4 h-4 mb-1.5 ${active ? "text-blue-600" : "text-slate-400"}`}
                        />
                        <p className="text-sm font-semibold text-slate-800">{label}</p>
                        <p className="text-xs text-slate-500">{hint}</p>
                      </button>
                    );
                  })}
                </div>

                {mode === "specific" && (
                  <div className="rounded-2xl border border-slate-200 overflow-hidden">
                    {functions.length > 6 && (
                      <div className="relative border-b border-slate-100">
                        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-slate-400" />
                        <input
                          value={query}
                          onChange={(e) => setQuery(e.target.value)}
                          placeholder="Search functions"
                          aria-label="Search functions"
                          className="w-full pl-9 pr-3 py-2 text-sm outline-none placeholder:text-slate-400"
                        />
                      </div>
                    )}
                    <div className="max-h-44 overflow-y-auto divide-y divide-slate-100">
                      {functions.length === 0 ? (
                        <p className="p-3 text-xs text-slate-400">No functions found.</p>
                      ) : filteredFunctions.length === 0 ? (
                        <p className="p-3 text-xs text-slate-400">No match.</p>
                      ) : (
                        filteredFunctions.map((fn) => {
                          const inputId = `share-fn-${fn.function_id}`;
                          return (
                            <label
                              key={fn.function_id}
                              htmlFor={inputId}
                              className="flex items-center gap-2.5 px-3 py-2 text-sm text-slate-700 cursor-pointer hover:bg-slate-50"
                            >
                              <Checkbox
                                id={inputId}
                                className="data-[state=checked]:bg-blue-600 data-[state=checked]:border-blue-600"
                                checked={ids.includes(fn.function_id)}
                                onCheckedChange={(v) => toggleFn(fn.function_id, v === true)}
                              />
                              {fn.function_name}
                            </label>
                          );
                        })
                      )}
                    </div>
                    <p className="px-3 py-2 bg-slate-50 text-xs text-slate-500 border-t border-slate-100">
                      {ids.length} selected · managers and admins can always open it.
                    </p>
                  </div>
                )}

                {dirty && (
                  <div className="flex items-center gap-3 rounded-2xl bg-amber-50 border border-amber-200 px-3 py-2.5">
                    <p className="flex-1 text-xs text-amber-800">
                      {needsFunction
                        ? "Pick at least one function, or choose Everyone."
                        : "You have unsaved access changes."}
                    </p>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setMode(baseMode);
                        setIds(baseIds);
                      }}
                      disabled={saving}
                      className="rounded-lg text-amber-800 hover:bg-amber-100"
                    >
                      Reset
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      onClick={handleSave}
                      disabled={saving || needsFunction}
                      className="rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold gap-1.5"
                    >
                      {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                      Save access
                    </Button>
                  </div>
                )}
              </div>
            )}
          </section>
        </div>
      </DialogContent>
    </Dialog>
  );
}
