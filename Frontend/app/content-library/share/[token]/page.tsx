"use client";

import React, { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { Download, Eye, Folder, Link2Off, Loader2, ShieldAlert, Smartphone, X } from "lucide-react";
import { useAuth } from "@/contexts/auth-context";
import { fetchWithAuth } from "@/lib/fetch-with-auth";
import { Button } from "@/components/ui/button";
import { FilePreviewModal } from "@/components/content-library/FilePreviewModal";
import {
  formatFileSize,
  getFileBadge,
  getFileIcon,
} from "@/components/content-library/file-display";

const API_BASE = process.env.NEXT_PUBLIC_BACKEND_URL || "";

type SharedItem = {
  id: string;
  title: string;
  description: string;
  file_url: string;
  file_type: string;
  file_size: number;
  category_id: string;
  created_at: string;
};

type Resolved = {
  link_type: "file" | "bundle" | "folder";
  title: string;
  items: SharedItem[];
  hidden_count: number;
};

type Blocked = { code: "not_found" | "cross_company" | "no_function_access" | "error"; message: string };

const FALLBACK_MESSAGES: Record<Blocked["code"], string> = {
  not_found: "This link was not found.",
  cross_company: "This link belongs to another organization and can't be opened with your account.",
  no_function_access:
    "Your function doesn't have access to this content. Contact your manager if you need it.",
  error: "Something went wrong while opening this link. Please try again.",
};

function SharedContent() {
  const params = useParams<{ token: string }>();
  const token = Array.isArray(params?.token) ? params.token[0] : params?.token;
  const router = useRouter();
  const { user, loading: authLoading } = useAuth();

  const [data, setData] = useState<Resolved | null>(null);
  const [blocked, setBlocked] = useState<Blocked | null>(null);
  const [loading, setLoading] = useState(true);
  const [preview, setPreview] = useState<SharedItem | null>(null);

  // Login required: send visitors to login and bring them straight back here.
  useEffect(() => {
    if (authLoading || user || !token) return;
    router.replace(`/login?next=${encodeURIComponent(`/content-library/share/${token}`)}`);
  }, [authLoading, user, token, router]);

  useEffect(() => {
    if (authLoading || !user || !token) return;
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const res = await fetchWithAuth(
          `${API_BASE}/api/content-library/share-links/${encodeURIComponent(token)}`
        );
        const body = await res.json().catch(() => ({}));
        if (cancelled) return;
        if (res.ok) {
          setData(body.data as Resolved);
          setBlocked(null);
        } else {
          const detail = body?.detail;
          const code: Blocked["code"] =
            detail && typeof detail === "object" && detail.code in FALLBACK_MESSAGES
              ? detail.code
              : res.status === 404
              ? "not_found"
              : "error";
          setBlocked({
            code,
            message:
              (detail && typeof detail === "object" && detail.message) ||
              FALLBACK_MESSAGES[code],
          });
          setData(null);
        }
      } catch {
        if (!cancelled) setBlocked({ code: "error", message: FALLBACK_MESSAGES.error });
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [authLoading, user, token]);

  if (authLoading || !user || loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F8FAFC]">
        <Loader2 className="w-6 h-6 animate-spin text-slate-400" aria-label="Loading" />
      </div>
    );
  }

  if (blocked) {
    const Icon = blocked.code === "not_found" || blocked.code === "error" ? Link2Off : ShieldAlert;
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F8FAFC] px-4">
        <div className="max-w-md w-full text-center rounded-3xl border border-slate-200 bg-white p-8 shadow-sm">
          <div className="mx-auto mb-4 w-12 h-12 rounded-2xl bg-slate-100 text-slate-500 flex items-center justify-center">
            <Icon className="w-6 h-6" strokeWidth={1.75} />
          </div>
          <h1 className="text-lg font-bold text-slate-900 mb-1.5">
            {blocked.code === "not_found" ? "Link not found" : blocked.code === "error" ? "Couldn't open link" : "You don't have access"}
          </h1>
          <p className="text-sm text-slate-500 mb-6">{blocked.message}</p>
          <Button
            onClick={() => router.push("/admin/content-library")}
            className="rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-semibold"
          >
            Go to Content Library
          </Button>
        </div>
      </div>
    );
  }

  if (!data) return null;

  return (
    <div className="min-h-screen bg-[#F8FAFC] px-4 py-10">
      <div className="max-w-3xl mx-auto">
        <div className="mb-6 flex items-center gap-3">
          <div className="w-10 h-10 rounded-2xl bg-blue-50 text-blue-600 flex items-center justify-center shrink-0">
            <Folder className="w-5 h-5" strokeWidth={1.75} />
          </div>
          <div className="min-w-0">
            <h1 className="text-lg font-bold text-slate-900 truncate">{data.title}</h1>
            <p className="text-xs text-slate-500">
              {data.link_type === "folder" ? "Shared folder" : data.link_type === "bundle" ? "Shared files" : "Shared file"}
              {" · "}
              {data.items.length} file{data.items.length !== 1 ? "s" : ""}
            </p>
          </div>
          <Button
            variant="outline"
            onClick={() => router.push("/admin/content-library")}
            className="ml-auto rounded-xl border-slate-200 text-slate-600"
          >
            Open Content Library
          </Button>
        </div>

        {data.hidden_count > 0 && (
          <div className="mb-4 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-800">
            {data.hidden_count} file{data.hidden_count !== 1 ? "s" : ""} in this link {data.hidden_count !== 1 ? "aren't" : "isn't"} available
            to your function and {data.hidden_count !== 1 ? "are" : "is"} not shown.
          </div>
        )}

        <div className="rounded-2xl border border-slate-200 bg-white divide-y divide-slate-100 overflow-hidden">
          {data.items.length === 0 && (
            <p className="p-8 text-center text-sm text-slate-500">This folder has no files yet.</p>
          )}
          {data.items.map((item) => (
            <div key={item.id} className="flex items-center gap-3 px-4 py-3">
              <div className="w-8 h-8 rounded-lg bg-slate-50 flex items-center justify-center shrink-0">
                {getFileIcon(item.file_type)}
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-slate-800 truncate">{item.title}</p>
                <p className="text-xs text-slate-400">
                  {getFileBadge(item.file_type, item.file_url)} · {formatFileSize(item.file_size)}
                </p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setPreview(item)}
                className="rounded-lg text-slate-600 gap-1.5"
              >
                <Eye className="w-4 h-4" /> Preview
              </Button>
              <Button asChild variant="ghost" size="sm" className="rounded-lg text-slate-600 gap-1.5">
                <a href={item.file_url} download target="_blank" rel="noopener noreferrer">
                  <Download className="w-4 h-4" /> Download
                </a>
              </Button>
            </div>
          ))}
        </div>
      </div>

      <FilePreviewModal
        item={preview}
        onClose={() => setPreview(null)}
        hasUploadAccess={false}
        onRequestDelete={() => {}}
        getFileIcon={getFileIcon}
        getFileBadge={getFileBadge}
        formatFileSize={formatFileSize}
      />
    </div>
  );
}

/**
 * On phones, offer to open the link in the LucidX app. Uses the app's own `lucidx://` scheme,
 * which works from any host (including tenants on a custom domain that Android/iOS app links
 * don't cover) and before login (the app finishes login, then opens the link).
 */
function OpenInAppBar() {
  const params = useParams<{ token: string }>();
  const token = Array.isArray(params?.token) ? params.token[0] : params?.token;
  const [show, setShow] = useState(false);

  useEffect(() => {
    setShow(/Android|iPhone|iPad|iPod/i.test(navigator.userAgent));
  }, []);

  if (!show || !token) return null;
  return (
    <div className="fixed inset-x-3 bottom-3 z-50 flex items-center gap-3 rounded-2xl bg-slate-900 px-4 py-3 text-white shadow-lg">
      <Smartphone className="w-5 h-5 shrink-0 text-blue-300" aria-hidden="true" />
      <p className="flex-1 text-sm font-medium">Open this in the LucidX app</p>
      <a
        href={`lucidx://content-library/share/${encodeURIComponent(token)}`}
        className="rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-semibold text-white"
      >
        Open app
      </a>
      <button
        type="button"
        onClick={() => setShow(false)}
        aria-label="Dismiss"
        className="p-1 text-slate-400 hover:text-white"
      >
        <X className="w-4 h-4" />
      </button>
    </div>
  );
}

export default function SharedContentPage() {
  return (
    <>
      <SharedContent />
      <OpenInAppBar />
    </>
  );
}
