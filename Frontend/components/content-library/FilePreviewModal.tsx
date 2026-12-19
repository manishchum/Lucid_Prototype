"use client";

import React, { useEffect, useState } from "react";
import {
  Download,
  ExternalLink,
  Link2,
  File,
  FileAudio,
  RotateCcw,
  Trash2,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";

export type PreviewableItem = {
  id: string;
  title: string;
  description?: string;
  file_url: string;
  file_type: string;
  file_size: number;
  created_at: string;
};

interface FilePreviewModalProps {
  item: PreviewableItem | null;
  onClose: () => void;
  hasUploadAccess: boolean;
  onRequestDelete: (item: PreviewableItem) => void;
  /** When provided, shows a Share button that copies a share link for this file. */
  onShare?: (item: PreviewableItem) => void;
  getFileIcon: (mimeType: string) => React.ReactNode;
  getFileBadge: (mimeType: string, url?: string) => string;
  formatFileSize: (bytes?: number) => string;
}

export function FilePreviewModal({
  item,
  onClose,
  hasUploadAccess,
  onRequestDelete,
  onShare,
  getFileIcon,
  getFileBadge,
  formatFileSize,
}: FilePreviewModalProps) {
  const [imageZoom, setImageZoom] = useState(1);
  const [textPreview, setTextPreview] = useState<string | null>(null);
  const [textLoading, setTextLoading] = useState(false);

  const type = (item?.file_type || "").toLowerCase();
  const url = item?.file_url || "";
  const lowerUrl = url.toLowerCase();

  const isImage = type.startsWith("image/");
  const isVideo = type.startsWith("video/");
  const isAudio = type.startsWith("audio/");
  const isPdf = type.includes("pdf") || lowerUrl.endsWith(".pdf");
  const isOfficeDoc =
    type.includes("document") ||
    type.includes("msword") ||
    type.includes("spreadsheet") ||
    type.includes("excel") ||
    type.includes("presentation") ||
    type.includes("powerpoint") ||
    lowerUrl.includes(".doc") ||
    lowerUrl.includes(".xls") ||
    lowerUrl.includes(".ppt");
  const isTextLike =
    type.startsWith("text/") ||
    type.includes("json") ||
    type.includes("csv") ||
    lowerUrl.endsWith(".txt") ||
    lowerUrl.endsWith(".md") ||
    lowerUrl.endsWith(".csv") ||
    lowerUrl.endsWith(".json");

  useEffect(() => {
    setImageZoom(1);
    setTextPreview(null);

    if (!item || !isTextLike || !url) return;

    let cancelled = false;
    setTextLoading(true);
    fetch(url)
      .then((res) => (res.ok ? res.text() : Promise.reject(new Error("fetch failed"))))
      .then((txt) => {
        if (!cancelled) {
          setTextPreview(txt.slice(0, 60000));
        }
      })
      .catch(() => {
        if (!cancelled) setTextPreview(null);
      })
      .finally(() => {
        if (!cancelled) setTextLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [item, isTextLike, url]);

  if (!item) return null;

  const badge = getFileBadge(item.file_type, item.file_url);
  const sizeLabel = formatFileSize(item.file_size);

  return (
    <Dialog open={Boolean(item)} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-5xl w-[95vw] h-[90vh] p-0 rounded-[28px] border-slate-200 overflow-hidden flex flex-col gap-0 origin-center [&>button]:hidden">
        <TooltipProvider delayDuration={250}>
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-100 bg-white shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-lg bg-slate-50 border border-slate-200/80 flex items-center justify-center shrink-0">
              {getFileIcon(item.file_type || "document")}
            </div>
            <div className="min-w-0">
              <DialogTitle className="text-base sm:text-lg font-bold text-slate-900 truncate">
                {item.title}
              </DialogTitle>
              <div className="flex items-center gap-2 mt-0.5 text-xs text-slate-500">
                <Badge
                  variant="secondary"
                  className="rounded-md bg-slate-100 text-slate-700 font-semibold text-[11px] px-1.5 py-0"
                >
                  {badge}
                </Badge>
                {sizeLabel !== "—" && <span>{sizeLabel}</span>}
                <span>•</span>
                <span>{new Date(item.created_at).toLocaleDateString()}</span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {isImage && (
              <div className="hidden sm:flex items-center gap-1 mr-2 rounded-xl border border-slate-200 bg-slate-50 p-1">
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      onClick={() => setImageZoom((z) => Math.max(0.5, z - 0.25))}
                      className="h-7 w-7 rounded-lg text-slate-600"
                      aria-label="Zoom out"
                    >
                      <ZoomOut className="w-3.5 h-3.5" strokeWidth={1.75} />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Zoom out</TooltipContent>
                </Tooltip>
                <span className="text-xs font-medium text-slate-600 w-11 text-center tabular-nums">
                  {Math.round(imageZoom * 100)}%
                </span>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      onClick={() => setImageZoom((z) => Math.min(2.5, z + 0.25))}
                      className="h-7 w-7 rounded-lg text-slate-600"
                      aria-label="Zoom in"
                    >
                      <ZoomIn className="w-3.5 h-3.5" strokeWidth={1.75} />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Zoom in</TooltipContent>
                </Tooltip>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      onClick={() => setImageZoom(1)}
                      className="h-7 w-7 rounded-lg text-slate-600"
                      aria-label="Reset zoom"
                    >
                      <RotateCcw className="w-3.5 h-3.5" strokeWidth={1.75} />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Reset zoom (100%)</TooltipContent>
                </Tooltip>
              </div>
            )}

            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  asChild
                  className="h-9 w-9 rounded-full text-slate-500 hover:text-slate-800"
                  aria-label="Open in new tab"
                >
                  <a href={url} target="_blank" rel="noreferrer">
                    <ExternalLink className="w-4 h-4" strokeWidth={1.75} />
                  </a>
                </Button>
              </TooltipTrigger>
              <TooltipContent>Open in new tab</TooltipContent>
            </Tooltip>

            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={onClose}
                  className="h-9 w-9 rounded-full text-slate-500 hover:text-slate-800"
                  aria-label="Close preview"
                >
                  <X className="w-4 h-4" strokeWidth={1.75} />
                </Button>
              </TooltipTrigger>
              <TooltipContent>Close preview</TooltipContent>
            </Tooltip>
          </div>
        </div>

        {/* Viewer Stage */}
        <div
          className={`flex-1 overflow-auto p-4 flex items-center justify-center ${
            isVideo ? "bg-slate-950" : "bg-slate-100/70"
          }`}
        >
          {isImage && (
            <div className="w-full h-full flex items-center justify-center overflow-auto">
              <img
                src={url}
                alt={item.title}
                style={{ transform: `scale(${imageZoom})` }}
                className="max-w-full max-h-full object-contain rounded-xl shadow-md transition-transform duration-150 origin-center"
              />
            </div>
          )}

          {isVideo && (
            <video
              src={url}
              controls
              className="max-w-full max-h-full rounded-xl shadow-2xl bg-black"
            />
          )}

          {isAudio && (
            <div className="w-full max-w-md bg-white p-8 rounded-[24px] shadow-sm border border-slate-200 flex flex-col items-center text-center">
              <div className="w-16 h-16 bg-blue-50 text-blue-600 rounded-2xl flex items-center justify-center mb-4">
                <FileAudio className="w-8 h-8" strokeWidth={1.75} />
              </div>
              <h3 className="text-base font-bold text-slate-900 mb-1 truncate w-full">
                {item.title}
              </h3>
              <p className="text-xs text-slate-500 mb-6">
                {badge} {sizeLabel !== "—" ? `• ${sizeLabel}` : ""}
              </p>
              <audio src={url} controls className="w-full outline-none" />
            </div>
          )}

          {isPdf && (
            <iframe
              src={url}
              title={item.title}
              className="w-full h-full rounded-xl shadow-sm border border-slate-200 bg-white"
            />
          )}

          {!isPdf && isOfficeDoc && url.startsWith("http") && (
            <iframe
              src={`https://view.officeapps.live.com/op/embed.aspx?src=${encodeURIComponent(
                url
              )}`}
              title={item.title}
              className="w-full h-full rounded-xl shadow-sm border border-slate-200 bg-white"
            />
          )}

          {isTextLike && (
            <div className="w-full h-full rounded-xl border border-slate-200 bg-white shadow-sm overflow-auto p-5">
              {textLoading ? (
                <div className="space-y-3">
                  <Skeleton className="h-4 w-2/3 rounded-md bg-slate-200" />
                  <Skeleton className="h-4 w-full rounded-md bg-slate-100" />
                  <Skeleton className="h-4 w-5/6 rounded-md bg-slate-100" />
                  <Skeleton className="h-4 w-11/12 rounded-md bg-slate-100" />
                  <Skeleton className="h-4 w-3/4 rounded-md bg-slate-100" />
                  <Skeleton className="h-4 w-4/5 rounded-md bg-slate-100" />
                </div>
              ) : textPreview !== null ? (
                <pre className="text-xs sm:text-sm text-slate-800 font-mono whitespace-pre-wrap break-words leading-relaxed">
                  {textPreview}
                </pre>
              ) : (
                <div className="h-full flex flex-col items-center justify-center text-center">
                  <p className="text-sm text-slate-500 mb-4">
                    Inline text preview unavailable. Download the file to view.
                  </p>
                  <Button asChild className="rounded-xl bg-blue-600 hover:bg-blue-700 text-white">
                    <a href={url} target="_blank" rel="noreferrer">
                      <Download className="w-4 h-4 mr-2" strokeWidth={1.75} />
                      Download
                    </a>
                  </Button>
                </div>
              )}
            </div>
          )}

          {!isImage &&
            !isVideo &&
            !isAudio &&
            !isPdf &&
            !(isOfficeDoc && url.startsWith("http")) &&
            !isTextLike && (
              <div className="flex flex-col items-center text-center max-w-sm bg-white p-8 rounded-[24px] border border-slate-200 shadow-sm">
                <div className="w-16 h-16 bg-slate-50 text-slate-400 rounded-2xl flex items-center justify-center mb-4 border border-slate-200/80">
                  <File className="w-8 h-8" strokeWidth={1.5} />
                </div>
                <h3 className="text-base font-bold text-slate-900 mb-1">
                  Preview not available
                </h3>
                <p className="text-xs sm:text-sm text-slate-500 mb-6">
                  Download this {badge} file to view it on your device.
                </p>
                <Button
                  asChild
                  className="rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-semibold gap-2"
                >
                  <a href={url} target="_blank" rel="noreferrer">
                    <Download className="w-4 h-4" strokeWidth={1.75} />
                    Download File
                  </a>
                </Button>
              </div>
            )}
        </div>

        {/* Clean Metadata Footer */}
        <div className="px-5 py-3.5 border-t border-slate-100 bg-white flex flex-wrap items-center justify-between gap-3 shrink-0">
          <p className="text-xs text-slate-500 truncate max-w-xl">
            {item.description || "No description provided."}
          </p>

          <div className="flex items-center gap-2 ml-auto">
            {onShare && (
              <Button
                type="button"
                variant="outline"
                onClick={() => onShare(item)}
                className="rounded-xl font-semibold text-slate-700 border-slate-200 hover:bg-slate-50 gap-2 text-xs sm:text-sm"
              >
                <Link2 className="w-4 h-4" strokeWidth={1.75} />
                Share
              </Button>
            )}
            {hasUploadAccess && (
              <Button
                type="button"
                variant="outline"
                onClick={() => onRequestDelete(item)}
                className="rounded-xl font-semibold text-red-600 border-red-200 hover:bg-red-50 hover:border-red-300 hover:text-red-700 gap-2 text-xs sm:text-sm"
              >
                <Trash2 className="w-4 h-4" strokeWidth={1.75} />
                Delete
              </Button>
            )}
            <Button
              asChild
              className="rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-semibold gap-2 text-xs sm:text-sm"
            >
              <a href={url} target="_blank" rel="noreferrer">
                <Download className="w-4 h-4" strokeWidth={1.75} />
                Download
              </a>
            </Button>
          </div>
        </div>
        </TooltipProvider>
      </DialogContent>
    </Dialog>
  );
}
