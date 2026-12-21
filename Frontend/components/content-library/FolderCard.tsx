"use client";

import React from "react";
import { Check, FolderPlus, Link2, Lock, MoreVertical, Plus, Upload } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

interface FolderCardProps {
  id: string;
  name: string;
  fileCount: number;
  selectMode?: boolean;
  selected?: boolean;
  /** Folder is limited to specific user functions. */
  restricted?: boolean;
  /** Manager-and-above only: how many share links include this folder. */
  shareCount?: number;
  /** Opens the Share dialog from the card menu. */
  onShare?: () => void;
  /** Managers: the dialog also manages access, so the menu says so. */
  canManageAccess?: boolean;
  onClick: () => void;
}

/**
 * 3-layer Apple-style blue folder card matching the approved Content Library design.
 */
export function FolderCard({
  id,
  name,
  fileCount,
  selectMode = false,
  selected = false,
  restricted = false,
  shareCount,
  onShare,
  canManageAccess = false,
  onClick,
}: FolderCardProps) {
  const hasMenu = !selectMode && Boolean(onShare);
  const gradBackId = `folder-back-${id}`;
  const gradFrontId = `folder-front-${id}`;

  return (
    <div className="relative snap-start">
    <button
      type="button"
      onClick={onClick}
      className={`group relative w-full text-left select-none snap-start transition-all duration-200 hover:-translate-y-1 outline-none focus:outline-none focus-visible:outline-none focus:ring-0 focus-visible:ring-0 [-webkit-tap-highlight-color:transparent] ${
        selectMode && selected
          ? "ring-2 ring-blue-600 ring-offset-2 rounded-[22px]"
          : ""
      }`}
    >
      <div className="relative aspect-[240/196] w-full drop-shadow-sm group-hover:drop-shadow-[0_14px_24px_rgba(37,99,235,0.18)] transition-all duration-200">
        <svg
          viewBox="0 0 240 196"
          fill="none"
          xmlns="http://www.w3.org/2000/svg"
          className="w-full h-full"
          aria-hidden="true"
        >
          <defs>
            <linearGradient id={gradBackId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#38BDF8" />
              <stop offset="100%" stopColor="#0284C7" />
            </linearGradient>
            <linearGradient
              id={gradFrontId}
              x1="120"
              y1="36"
              x2="120"
              y2="196"
              gradientUnits="userSpaceOnUse"
            >
              <stop offset="0%" stopColor="#38BDF8" />
              <stop offset="45%" stopColor="#1D8FE1" />
              <stop offset="100%" stopColor="#005BEA" />
            </linearGradient>
          </defs>

          {/* Back Tab Layer */}
          <path
            d="M8 22C8 10.9543 16.9543 2 28 2H74C82.5 2 88.5 6.5 93.5 12.5C97.5 17.3 102 20 109 20H216C227.046 20 236 28.9543 236 40V168C236 179.046 227.046 188 216 188H28C16.9543 188 8 179.046 8 168V22Z"
            fill={`url(#${gradBackId})`}
          />
          {/* White Paper Sheet Peeking Out */}
          <rect x="18" y="30" width="208" height="32" rx="10" fill="#FFFFFF" />
          {/* Front Blue-Gradient Body */}
          <rect
            x="8"
            y="42"
            width="228"
            height="148"
            rx="20"
            fill={`url(#${gradFrontId})`}
          />
          <rect
            x="8.75"
            y="42.75"
            width="226.5"
            height="146.5"
            rx="19.25"
            stroke="white"
            strokeOpacity="0.28"
            strokeWidth="1.5"
          />
        </svg>

        {/* Select Mode Checkbox */}
        {selectMode && (
          <span
            className={`absolute top-[28%] right-[9%] w-5 h-5 rounded-full border-2 flex items-center justify-center transition-all duration-150 origin-center ${
              selected
                ? "bg-white border-white text-blue-600 shadow scale-105"
                : "border-white/80 bg-blue-900/20 scale-100"
            }`}
          >
            {selected && <Check className="w-3 h-3" strokeWidth={2.5} />}
          </span>
        )}

        {/* Folder Name & File Count anchored bottom-left inside front body */}
        <div
          className={`absolute bottom-[11%] left-[10%] text-white pointer-events-none ${
            hasMenu ? "right-[22%]" : "right-[10%]"
          }`}
        >
          <div className="flex items-center gap-1.5 text-sm sm:text-base font-bold leading-snug drop-shadow-sm">
            {restricted && (
              <span title="Restricted to specific functions" className="shrink-0">
                <Lock className="w-3.5 h-3.5" aria-hidden="true" />
                <span className="sr-only">Restricted folder</span>
              </span>
            )}
            <span className="truncate">{name}</span>
          </div>
          <div className="text-xs text-white/85 font-medium mt-0.5 truncate">
            Files: {fileCount}
            {typeof shareCount === "number" && (
              <span title="Share links created for this folder">
                {" · "}Shared {shareCount}×
              </span>
            )}
          </div>
        </div>
      </div>
    </button>

    {/* Card menu: sits in the folder's label row, inside the folder body. */}
    {hasMenu && (
      <div className="absolute bottom-[10%] right-[8%] z-10">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label={`Folder options for ${name}`}
              className="w-8 h-8 rounded-full text-white/90 flex items-center justify-center hover:bg-white/20 focus-visible:ring-2 focus-visible:ring-white outline-none"
            >
              <MoreVertical className="w-4 h-4" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="rounded-xl">
            {onShare && (
              <DropdownMenuItem onClick={onShare} className="gap-2">
                <Link2 className="w-4 h-4" />
                {canManageAccess ? "Share & manage access" : "Share folder"}
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    )}
    </div>
  );
}

interface AddNewFolderCardProps {
  onUploadAsset: () => void;
  onCreateFolder: () => void;
}

/**
 * In-grid dashed folder card with a shadcn DropdownMenu for Upload Asset or Create Folder.
 */
export function AddNewFolderCard({
  onUploadAsset,
  onCreateFolder,
}: AddNewFolderCardProps) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="group relative w-full text-left select-none snap-start transition-all duration-200 hover:-translate-y-1 outline-none focus:outline-none focus-visible:outline-none focus:ring-0 focus-visible:ring-0 [-webkit-tap-highlight-color:transparent]"
        >
          <div className="relative aspect-[240/196] w-full">
            <svg
              viewBox="0 0 240 196"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
              className="w-full h-full"
              aria-hidden="true"
            >
              <path
                d="M8 22C8 10.9543 16.9543 2 28 2H74C82.5 2 88.5 6.5 93.5 12.5C97.5 17.3 102 20 109 20H216C227.046 20 236 28.9543 236 40V168C236 179.046 227.046 188 216 188H28C16.9543 188 8 179.046 8 168V22Z"
                className="fill-white/30 group-hover:fill-blue-50/45 stroke-blue-300 group-hover:stroke-blue-500 transition-colors duration-200"
                strokeWidth="2.2"
                strokeDasharray="7 6"
                strokeLinecap="round"
              />
            </svg>

            <div className="absolute left-[10%] right-[9%] top-[22%] bottom-[11%] flex flex-col justify-between pointer-events-none">
              <div>
                <div className="text-sm sm:text-base font-bold text-blue-600">
                  Add new
                </div>
                <div className="text-xs text-slate-500 mt-1 leading-snug">
                  Upload asset or create folder
                </div>
              </div>
              <div className="flex justify-end">
                <div className="w-10 h-10 rounded-full bg-blue-600 text-white flex items-center justify-center shadow-md shadow-blue-600/25 group-hover:bg-blue-700 group-hover:scale-105 transition-all duration-200 origin-center">
                  <Plus className="w-5 h-5" strokeWidth={2} />
                </div>
              </div>
            </div>
          </div>
        </button>
      </DropdownMenuTrigger>

      <DropdownMenuContent
        align="end"
        sideOffset={8}
        className="w-52 rounded-xl p-1 border-slate-200 shadow-xl origin-bottom-right"
      >
        <DropdownMenuItem
          onClick={onUploadAsset}
          className="rounded-lg px-2.5 py-2 text-xs font-semibold text-slate-700 focus:bg-blue-50 focus:text-blue-700 cursor-pointer gap-2.5"
        >
          <span className="w-6 h-6 rounded-md bg-blue-50 text-blue-600 flex items-center justify-center shrink-0">
            <Upload className="w-3.5 h-3.5" strokeWidth={1.75} />
          </span>
          Upload Asset
        </DropdownMenuItem>
        <DropdownMenuItem
          onClick={onCreateFolder}
          className="rounded-lg px-2.5 py-2 text-xs font-semibold text-slate-700 focus:bg-blue-50 focus:text-blue-700 cursor-pointer gap-2.5"
        >
          <span className="w-6 h-6 rounded-md bg-blue-50 text-blue-600 flex items-center justify-center shrink-0">
            <FolderPlus className="w-3.5 h-3.5" strokeWidth={1.75} />
          </span>
          Create Folder
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
