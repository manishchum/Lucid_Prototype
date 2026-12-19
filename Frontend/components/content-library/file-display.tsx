import React from "react";
import { File, FileAudio, FileImage, FileText, FileVideo } from "lucide-react";

export const getFileIcon = (mimeType: string) => {
  const t = (mimeType || "").toLowerCase();
  if (t.startsWith("image/"))
    return <FileImage className="w-4 h-4 text-sky-500" strokeWidth={1.75} />;
  if (t.startsWith("audio/"))
    return <FileAudio className="w-4 h-4 text-blue-500" strokeWidth={1.75} />;
  if (t.startsWith("video/"))
    return <FileVideo className="w-4 h-4 text-blue-600" strokeWidth={1.75} />;
  if (t.includes("pdf"))
    return <FileText className="w-4 h-4 text-red-500" strokeWidth={1.75} />;
  if (t.includes("document") || t.includes("msword"))
    return <FileText className="w-4 h-4 text-blue-700" strokeWidth={1.75} />;
  if (t.includes("spreadsheet") || t.includes("excel"))
    return (
      <FileText className="w-4 h-4 text-emerald-600" strokeWidth={1.75} />
    );
  return <File className="w-4 h-4 text-slate-500" strokeWidth={1.75} />;
};

export const getFileBadge = (mimeType: string, url?: string) => {
  const t = (mimeType || "").toLowerCase();
  const u = (url || "").toLowerCase();
  if (t.startsWith("image/")) return "IMAGE";
  if (t.startsWith("video/")) return "VIDEO";
  if (t.startsWith("audio/")) return "AUDIO";
  if (t.includes("pdf") || u.endsWith(".pdf")) return "PDF";
  if (t.includes("spreadsheet") || t.includes("excel") || u.includes(".xls"))
    return "SHEET";
  if (
    t.includes("presentation") ||
    t.includes("powerpoint") ||
    u.includes(".ppt")
  )
    return "SLIDES";
  if (t.includes("document") || t.includes("msword") || u.includes(".doc"))
    return "DOC";
  return "FILE";
};

export const formatFileSize = (bytes?: number) => {
  if (!bytes || bytes <= 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};
