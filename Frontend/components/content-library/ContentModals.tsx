"use client";

import React, { useEffect, useMemo, useRef } from "react";
import { FolderPlus, Loader2, Plus, Upload, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { extractDroppedFiles } from "./file-drop-utils";

export type CategoryOption = {
  id: string;
  name: string;
};

export type UploadQueueItem = {
  id: string;
  file: File;
  title: string;
  description: string;
};

interface UploadAssetModalProps {
  open: boolean;
  onClose: () => void;
  categories: CategoryOption[];
  queue: UploadQueueItem[];
  activeQueueId: string | null;
  onSelectQueueItem: (id: string) => void;
  onAddFiles: (files: File[], droppedFolderName?: string | null) => void;
  onRemoveQueueItem: (id: string) => void;
  onUpdateQueueItem: (
    id: string,
    patch: Partial<Pick<UploadQueueItem, "title" | "description">>
  ) => void;
  uploadCategoryId: string;
  onCategoryChange: (val: string) => void;
  droppedFolderName: string | null;
  createFolderFromDrop: boolean;
  onToggleCreateFolderFromDrop: (val: boolean) => void;
  isAtRoot: boolean;
  isUploading: boolean;
  uploadProgress: { current: number; total: number } | null;
  onPublish: () => void;
  onOversizedFiles: (names: string[]) => void;
  getFileIcon: (mimeType: string) => React.ReactNode;
}

const MAX_SIZE_BYTES = 50 * 1024 * 1024;

export function UploadAssetModal({
  open,
  onClose,
  categories,
  queue,
  activeQueueId,
  onSelectQueueItem,
  onAddFiles,
  onRemoveQueueItem,
  onUpdateQueueItem,
  uploadCategoryId,
  onCategoryChange,
  droppedFolderName,
  createFolderFromDrop,
  onToggleCreateFolderFromDrop,
  isAtRoot,
  isUploading,
  uploadProgress,
  onPublish,
  onOversizedFiles,
  getFileIcon,
}: UploadAssetModalProps) {
  const fileInputRef = useRef<HTMLInputElement>(null);

  const activeItem =
    queue.find((q) => q.id === activeQueueId) || queue[0] || null;

  const activeImagePreviewUrl = useMemo(() => {
    if (!activeItem) return null;
    if (!activeItem.file.type.startsWith("image/")) return null;
    return URL.createObjectURL(activeItem.file);
  }, [activeItem]);

  useEffect(() => {
    return () => {
      if (activeImagePreviewUrl) {
        URL.revokeObjectURL(activeImagePreviewUrl);
      }
    };
  }, [activeImagePreviewUrl]);

  const handleInputFiles = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const valid: File[] = [];
    const oversized: string[] = [];
    Array.from(fileList).forEach((f) => {
      if (f.size > MAX_SIZE_BYTES) oversized.push(f.name);
      else valid.push(f);
    });
    if (oversized.length > 0) onOversizedFiles(oversized);
    if (valid.length > 0) onAddFiles(valid, null);
  };

  const handleDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    const { files, folderName, oversizedNames } = await extractDroppedFiles(
      e.dataTransfer
    );
    if (oversizedNames.length > 0) onOversizedFiles(oversizedNames);
    if (files.length > 0) onAddFiles(files, folderName);
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !next && !isUploading && onClose()}>
      <DialogContent className="sm:max-w-3xl w-[95vw] rounded-[28px] p-5 border-slate-200 gap-5 origin-center">
        <TooltipProvider delayDuration={250}>
        <DialogHeader>
          <div className="flex items-center justify-between gap-3">
            <div>
              <DialogTitle className="text-lg font-bold text-slate-900">
                {queue.length > 1
                  ? `Upload ${queue.length} Assets`
                  : "Upload Asset"}
              </DialogTitle>
              <DialogDescription className="text-xs text-slate-500 mt-0.5">
                Drop files or an entire folder. Click any queued file to edit its
                title and description.
              </DialogDescription>
            </div>
            {queue.length > 0 && (
              <Badge
                variant="secondary"
                className="rounded-lg bg-blue-50 text-blue-700 font-semibold text-xs px-2.5 py-1 shrink-0"
              >
                {queue.length} queued
              </Badge>
            )}
          </div>
        </DialogHeader>

        {/* Two-Column Split Layout */}
        <div className="grid grid-cols-1 md:grid-cols-12 gap-5">
          {/* Left Column: Dropzone + Live File Preview / Queue */}
          <div className="md:col-span-5 flex flex-col gap-3">
            <div
              onClick={() => fileInputRef.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={handleDrop}
              className={`border-2 border-dashed border-blue-300 rounded-xl bg-blue-50/40 hover:bg-blue-50/70 text-center cursor-pointer transition-colors ${
                queue.length === 0 ? "p-8 flex-1 flex flex-col justify-center" : "p-3.5"
              }`}
            >
              <div className="w-10 h-10 mx-auto mb-2 rounded-full bg-white border border-slate-200 shadow-2xs flex items-center justify-center text-blue-600">
                {queue.length === 0 ? (
                  <Upload className="w-4 h-4" strokeWidth={1.75} />
                ) : (
                  <Plus className="w-4 h-4" strokeWidth={2} />
                )}
              </div>
              <p className="text-xs sm:text-sm font-bold text-slate-900">
                {queue.length === 0
                  ? "Drop files or folder here"
                  : "Add more files"}
              </p>
              <p className="text-[11px] text-slate-500 mt-0.5">
                Max 50 MB per file
              </p>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                className="hidden"
                onChange={(e) => {
                  handleInputFiles(e.target.files);
                  e.target.value = "";
                }}
              />
            </div>

            {/* Single File Live Preview Card */}
            {queue.length === 1 && activeItem && (
              <div className="rounded-2xl border border-slate-200 bg-slate-50/80 p-3 space-y-2.5">
                {activeImagePreviewUrl ? (
                  <div className="h-36 w-full rounded-lg overflow-hidden bg-white border border-slate-200/70 flex items-center justify-center">
                    <img
                      src={activeImagePreviewUrl}
                      alt={activeItem.file.name}
                      className="max-h-full max-w-full object-contain"
                    />
                  </div>
                ) : (
                  <div className="h-24 w-full rounded-lg bg-white border border-slate-200/70 flex flex-col items-center justify-center gap-1.5">
                    {getFileIcon(activeItem.file.type || "document")}
                    <span className="text-[11px] font-semibold text-slate-500 uppercase">
                      {activeItem.file.name.split(".").pop() || "FILE"}
                    </span>
                  </div>
                )}
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-xs font-bold text-slate-800 truncate">
                      {activeItem.file.name}
                    </p>
                    <p className="text-[11px] text-slate-500">
                      {(activeItem.file.size / 1024).toFixed(1)} KB
                    </p>
                  </div>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => onRemoveQueueItem(activeItem.id)}
                        className="h-7 w-7 rounded-lg text-slate-400 hover:text-red-600 shrink-0"
                        aria-label="Remove file"
                      >
                        <X className="w-3.5 h-3.5" strokeWidth={1.75} />
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent>Remove from queue</TooltipContent>
                  </Tooltip>
                </div>
              </div>
            )}

            {/* Multi-File Queue List */}
            {queue.length > 1 && (
              <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-2 max-h-56 overflow-y-auto space-y-1.5 snap-y snap-proximity">
                {queue.map((q) => {
                  const isActive = activeItem?.id === q.id;
                  return (
                    <div
                      key={q.id}
                      onClick={() => onSelectQueueItem(q.id)}
                      className={`snap-start flex items-center justify-between gap-2 p-2 rounded-lg cursor-pointer transition-colors ${
                        isActive
                          ? "bg-white border border-blue-300 shadow-2xs"
                          : "hover:bg-white/80 border border-transparent"
                      }`}
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="w-7 h-7 rounded-md bg-slate-100 flex items-center justify-center shrink-0">
                          {getFileIcon(q.file.type || "document")}
                        </div>
                        <div className="min-w-0">
                          <p className="text-xs font-semibold text-slate-800 truncate">
                            {q.title || q.file.name}
                          </p>
                          <p className="text-[11px] text-slate-400">
                            {(q.file.size / 1024).toFixed(0)} KB
                          </p>
                        </div>
                      </div>
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onRemoveQueueItem(q.id);
                            }}
                            className="p-1 rounded-md text-slate-400 hover:text-red-600 hover:bg-red-50 shrink-0"
                            aria-label="Remove file"
                          >
                            <X className="w-3.5 h-3.5" strokeWidth={1.75} />
                          </button>
                        </TooltipTrigger>
                        <TooltipContent>Remove from queue</TooltipContent>
                      </Tooltip>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Right Column: Metadata Form */}
          <div className="md:col-span-7 space-y-3.5">
            {isAtRoot && droppedFolderName && (
              <label className="flex items-center gap-2.5 rounded-xl border border-blue-200 bg-blue-50/60 px-3 py-2.5 cursor-pointer">
                <Checkbox
                  checked={createFolderFromDrop}
                  onCheckedChange={(checked) =>
                    onToggleCreateFolderFromDrop(Boolean(checked))
                  }
                  className="border-blue-400 data-[state=checked]:bg-blue-600 data-[state=checked]:border-blue-600"
                />
                <span className="text-xs font-semibold text-slate-700">
                  Create folder{" "}
                  <span className="text-blue-700">"{droppedFolderName}"</span>{" "}
                  and upload into it
                </span>
              </label>
            )}

            <div className="space-y-1.5">
              <Label className="text-xs font-bold text-slate-700">
                Target Folder
              </Label>
              <Select
                value={uploadCategoryId}
                onValueChange={onCategoryChange}
                disabled={isAtRoot && Boolean(droppedFolderName) && createFolderFromDrop}
              >
                <SelectTrigger className="rounded-xl border-slate-200 focus:ring-blue-500/20">
                  <SelectValue placeholder="Select a folder..." />
                </SelectTrigger>
                <SelectContent className="rounded-xl">
                  {categories.map((c) => (
                    <SelectItem key={c.id} value={c.id} className="rounded-lg">
                      {c.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="asset-title" className="text-xs font-bold text-slate-700">
                {queue.length > 1 ? "Selected File Title" : "Asset Title"}
              </Label>
              <Input
                id="asset-title"
                disabled={!activeItem}
                value={activeItem?.title || ""}
                onChange={(e) =>
                  activeItem &&
                  onUpdateQueueItem(activeItem.id, { title: e.target.value })
                }
                placeholder={
                  activeItem ? "Enter asset title..." : "Select a file first"
                }
                className="rounded-xl border-slate-200 focus-visible:ring-blue-500/20 focus-visible:border-blue-500"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="asset-desc" className="text-xs font-bold text-slate-700">
                {queue.length > 1
                  ? "Selected File Description (optional)"
                  : "Description (optional)"}
              </Label>
              <Textarea
                id="asset-desc"
                rows={4}
                disabled={!activeItem}
                value={activeItem?.description || ""}
                onChange={(e) =>
                  activeItem &&
                  onUpdateQueueItem(activeItem.id, {
                    description: e.target.value,
                  })
                }
                placeholder="Briefly describe what this asset contains..."
                className="rounded-xl border-slate-200 focus-visible:ring-blue-500/20 focus-visible:border-blue-500 resize-none"
              />
            </div>
          </div>
        </div>

        <DialogFooter className="gap-2 sm:gap-2 items-center">
          {uploadProgress && (
            <span className="text-xs font-semibold text-blue-600 mr-auto">
              Uploading {uploadProgress.current} of {uploadProgress.total}...
            </span>
          )}
          <Button
            type="button"
            variant="outline"
            disabled={isUploading}
            onClick={onClose}
            className="rounded-xl border-slate-200 text-slate-600"
          >
            Cancel
          </Button>
          <Button
            type="button"
            onClick={onPublish}
            disabled={isUploading || queue.length === 0}
            className="rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-bold gap-2"
          >
            {isUploading ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Upload className="w-4 h-4" strokeWidth={1.75} />
            )}
            {queue.length > 1 ? `Publish ${queue.length} Assets` : "Publish Asset"}
          </Button>
        </DialogFooter>
        </TooltipProvider>
      </DialogContent>
    </Dialog>
  );
}

interface CreateFolderModalProps {
  open: boolean;
  onClose: () => void;
  folderName: string;
  onFolderNameChange: (val: string) => void;
  isCreating: boolean;
  onCreate: () => void;
  functions?: FunctionOption[];
  selectedFunctionIds?: string[];
  onSelectedFunctionIdsChange?: (ids: string[]) => void;
}

export type FunctionOption = {
  function_id: string;
  function_name: string;
};

interface FunctionAccessPickerProps {
  functions: FunctionOption[];
  selectedIds: string[];
  onChange: (ids: string[]) => void;
  idPrefix: string;
}

/**
 * Checkbox list of the company's functions. Nothing selected = the folder is
 * visible to everyone in the company; otherwise only the ticked functions
 * (managers and admins always see every folder).
 */
export function FunctionAccessPicker({
  functions,
  selectedIds,
  onChange,
  idPrefix,
}: FunctionAccessPickerProps) {
  const toggle = (id: string, checked: boolean) =>
    onChange(
      checked ? [...selectedIds, id] : selectedIds.filter((x) => x !== id)
    );

  return (
    <div className="space-y-1.5">
      <Label className="text-xs font-bold text-slate-700">Who can access</Label>
      <p className="text-xs text-slate-500">
        {selectedIds.length === 0
          ? "Everyone in your company. Tick functions below to restrict this folder."
          : `Only ${selectedIds.length} selected function${
              selectedIds.length !== 1 ? "s" : ""
            } (plus managers and admins).`}
      </p>
      <div className="max-h-44 overflow-y-auto rounded-xl border border-slate-200 divide-y divide-slate-100">
        {functions.length === 0 ? (
          <p className="p-3 text-xs text-slate-400">No functions found.</p>
        ) : (
          functions.map((fn) => {
            const inputId = `${idPrefix}-${fn.function_id}`;
            return (
              <label
                key={fn.function_id}
                htmlFor={inputId}
                className="flex items-center gap-2.5 px-3 py-2 text-sm text-slate-700 cursor-pointer hover:bg-slate-50"
              >
                <Checkbox
                  id={inputId}
                  checked={selectedIds.includes(fn.function_id)}
                  onCheckedChange={(v) => toggle(fn.function_id, v === true)}
                />
                {fn.function_name}
              </label>
            );
          })
        )}
      </div>
      {selectedIds.length > 0 && (
        <button
          type="button"
          onClick={() => onChange([])}
          className="text-xs font-semibold text-blue-600 hover:underline"
        >
          Make visible to everyone
        </button>
      )}
    </div>
  );
}

export function CreateFolderModal({
  open,
  onClose,
  folderName,
  onFolderNameChange,
  isCreating,
  onCreate,
  functions = [],
  selectedFunctionIds = [],
  onSelectedFunctionIdsChange,
}: CreateFolderModalProps) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="sm:max-w-md rounded-[28px] p-4 sm:p-5 border-slate-200 gap-5 origin-center">
        <DialogHeader>
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center shrink-0">
              <FolderPlus className="w-5 h-5" strokeWidth={1.75} />
            </div>
            <div>
              <DialogTitle className="text-base font-bold text-slate-900">
                Create New Folder
              </DialogTitle>
              <DialogDescription className="text-xs text-slate-500">
                Group related documents and assets together.
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        <div className="space-y-1.5">
          <Label htmlFor="folder-name" className="text-xs font-bold text-slate-700">
            Folder Name
          </Label>
          <Input
            id="folder-name"
            value={folderName}
            onChange={(e) => onFolderNameChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && folderName.trim() && !isCreating) {
                onCreate();
              }
            }}
            placeholder="e.g., Customer Case Studies"
            autoFocus
            className="rounded-xl border-slate-200 focus-visible:ring-blue-500/20 focus-visible:border-blue-500"
          />
        </div>

        {onSelectedFunctionIdsChange && (
          <FunctionAccessPicker
            functions={functions}
            selectedIds={selectedFunctionIds}
            onChange={onSelectedFunctionIdsChange}
            idPrefix="create-folder"
          />
        )}

        <DialogFooter className="gap-2 sm:gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            className="rounded-xl border-slate-200 text-slate-600"
          >
            Cancel
          </Button>
          <Button
            type="button"
            onClick={onCreate}
            disabled={isCreating || !folderName.trim()}
            className="rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-bold gap-2"
          >
            {isCreating && <Loader2 className="w-4 h-4 animate-spin" />}
            Create Folder
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

interface MoveItemsModalProps {
  open: boolean;
  onClose: () => void;
  selectedCount: number;
  categories: CategoryOption[];
  targetCategoryId: string;
  onTargetCategoryChange: (val: string) => void;
  isMoving: boolean;
  onConfirmMove: () => void;
}

export function MoveItemsModal({
  open,
  onClose,
  selectedCount,
  categories,
  targetCategoryId,
  onTargetCategoryChange,
  isMoving,
  onConfirmMove,
}: MoveItemsModalProps) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="sm:max-w-md rounded-[28px] p-4 sm:p-5 border-slate-200 gap-5 origin-center">
        <DialogHeader>
          <DialogTitle className="text-base font-bold text-slate-900">
            Move {selectedCount} Item{selectedCount !== 1 ? "s" : ""}
          </DialogTitle>
          <DialogDescription className="text-xs text-slate-500">
            Choose a destination folder.
          </DialogDescription>
        </DialogHeader>

        <Select value={targetCategoryId} onValueChange={onTargetCategoryChange}>
          <SelectTrigger className="rounded-xl border-slate-200 focus:ring-blue-500/20">
            <SelectValue placeholder="Select destination folder..." />
          </SelectTrigger>
          <SelectContent className="rounded-xl">
            {categories.map((c) => (
              <SelectItem key={c.id} value={c.id} className="rounded-lg">
                {c.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <DialogFooter className="gap-2 sm:gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            className="rounded-xl border-slate-200 text-slate-600"
          >
            Cancel
          </Button>
          <Button
            type="button"
            onClick={onConfirmMove}
            disabled={isMoving || !targetCategoryId}
            className="rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-bold gap-2"
          >
            {isMoving && <Loader2 className="w-4 h-4 animate-spin" />}
            Move Items
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
