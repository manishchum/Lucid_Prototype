"use client";

import React, { useEffect, useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { useAuth } from "@/contexts/auth-context";
import { fetchWithAuth } from "@/lib/fetch-with-auth";
import {
  FileText,
  FileImage,
  FileAudio,
  FileVideo,
  File,
  Search,
  ArrowLeft,
  X,
  Loader2,
  Trash2,
  Download,
  FolderInput,
  Link2,
  CheckSquare,
  ArrowUpDown,
  ChevronRight,
  Check,
  Plus,
  Upload,
} from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import {
  AddNewFolderCard,
  FolderCard,
} from "@/components/content-library/FolderCard";
import {
  CreateFolderModal,
  FunctionOption,
  MoveItemsModal,
  UploadAssetModal,
  UploadQueueItem,
} from "@/components/content-library/ContentModals";
import { FilePreviewModal } from "@/components/content-library/FilePreviewModal";
import {
  ShareAccessModal,
  type ShareAccessFolder,
  type ShareTarget,
} from "@/components/content-library/ShareAccessModal";
import {
  formatFileSize,
  getFileBadge,
  getFileIcon,
} from "@/components/content-library/file-display";
import { extractDroppedFiles } from "@/components/content-library/file-drop-utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";

const API_BASE = process.env.NEXT_PUBLIC_BACKEND_URL || "";

type Category = {
  id: string;
  name: string;
  created_at?: string;
  /** True when the folder is limited to specific user functions. */
  restricted?: boolean;
  /** Only returned to managers/admins. */
  function_ids?: string[];
  /** Only returned to managers/admins: folder share links created. */
  share_count?: number;
};

type ContentItem = {
  id: string;
  title: string;
  description: string;
  file_url: string;
  file_type: string;
  file_size: number;
  category_id: string;
  created_at: string;
  /** Manager-and-above only: share links that include this file. */
  share_count?: number;
};

type SortOption = "newest" | "az" | "most_files";

export default function AdminContentLibrary() {
  const {
    user,
    loading: authLoading,
    isAdmin,
    isSuperAdmin,
    isManager,
    isDeveloper,
  } = useAuth();
  const { toast } = useToast();

  const [categories, setCategories] = useState<Category[]>([]);
  const [activeCategory, setActiveCategory] = useState<string | null>(null);
  const [items, setItems] = useState<ContentItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [searchQuery, setSearchQuery] = useState("");
  const [sortBy, setSortBy] = useState<SortOption>("newest");

  // Select / Bulk Action State (root folder selectMode; inside folder driven by selectedIds)
  const [selectMode, setSelectMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [isBulkBusy, setIsBulkBusy] = useState(false);

  // Page-level Drag & Drop State
  const [isPageDragging, setIsPageDragging] = useState(false);
  const dragDepthRef = useRef(0);

  // Delete Confirmation AlertDialog State
  const [deleteConfirmTarget, setDeleteConfirmTarget] = useState<
    | { type: "single"; itemId: string; title: string }
    | { type: "bulk_files" }
    | { type: "bulk_folders" }
    | null
  >(null);

  // Preview Modal State
  const [selectedItem, setSelectedItem] = useState<ContentItem | null>(null);

  // Upload Modal & Bulk Queue State
  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadQueue, setUploadQueue] = useState<UploadQueueItem[]>([]);
  const [activeQueueId, setActiveQueueId] = useState<string | null>(null);
  const [uploadCategoryId, setUploadCategoryId] = useState("");
  const [droppedFolderName, setDroppedFolderName] = useState<string | null>(null);
  const [createFolderFromDrop, setCreateFolderFromDrop] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<{
    current: number;
    total: number;
  } | null>(null);

  // Create Folder Modal State
  const [folderModalOpen, setFolderModalOpen] = useState(false);
  const [newFolderName, setNewFolderName] = useState("");
  const [newFolderFunctionIds, setNewFolderFunctionIds] = useState<string[]>([]);
  const [isCreatingFolder, setIsCreatingFolder] = useState(false);

  // Folder access (which user functions may open a folder) — managers only
  const [functions, setFunctions] = useState<FunctionOption[]>([]);
  // Combined Share & access dialog
  const [shareTarget, setShareTarget] = useState<ShareTarget | null>(null);

  // Move Items Modal State
  const [moveModalOpen, setMoveModalOpen] = useState(false);
  const [moveTargetCategoryId, setMoveTargetCategoryId] = useState("");
  const [isMovingItems, setIsMovingItems] = useState(false);

  const hasUploadAccess = isAdmin || isSuperAdmin || isManager || isDeveloper;

  useEffect(() => {
    if (!authLoading && user) {
      loadCategories();
      loadItems();
      if (hasUploadAccess) loadFunctions();
    }
  }, [user, authLoading]);

  useEffect(() => {
    if (!hasUploadAccess || uploadModalOpen) {
      dragDepthRef.current = 0;
      setIsPageDragging(false);
      return;
    }

    const hasFiles = (e: DragEvent) =>
      Array.from(e.dataTransfer?.types || []).includes("Files");

    const resetDrag = () => {
      dragDepthRef.current = 0;
      setIsPageDragging(false);
    };

    const onWindowDragEnter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      dragDepthRef.current += 1;
      setIsPageDragging(true);
    };

    const onWindowDragOver = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
    };

    const onWindowDragLeave = (e: DragEvent) => {
      dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
      if (dragDepthRef.current === 0 || e.relatedTarget === null) {
        resetDrag();
      }
    };

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") resetDrag();
    };

    window.addEventListener("dragenter", onWindowDragEnter);
    window.addEventListener("dragover", onWindowDragOver);
    window.addEventListener("dragleave", onWindowDragLeave);
    window.addEventListener("drop", resetDrag);
    window.addEventListener("dragend", resetDrag);
    window.addEventListener("blur", resetDrag);
    window.addEventListener("keydown", onKeyDown);

    return () => {
      window.removeEventListener("dragenter", onWindowDragEnter);
      window.removeEventListener("dragover", onWindowDragOver);
      window.removeEventListener("dragleave", onWindowDragLeave);
      window.removeEventListener("drop", resetDrag);
      window.removeEventListener("dragend", resetDrag);
      window.removeEventListener("blur", resetDrag);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [hasUploadAccess, uploadModalOpen]);

  const loadCategories = async () => {
    try {
      const res = await fetchWithAuth(
        `${API_BASE}/api/content-library/categories`
      );
      if (res.ok) {
        const data = await res.json();
        setCategories(data.data || []);
      }
    } catch (e) {
      console.error("Failed to load categories", e);
    }
  };

  const loadFunctions = async () => {
    try {
      const res = await fetchWithAuth(`${API_BASE}/api/functions/`);
      if (res.ok) {
        const data = await res.json();
        setFunctions(
          (data.data || []).map((f: any) => ({
            function_id: f.function_id,
            function_name: f.function_name,
          }))
        );
      }
    } catch (e) {
      console.error("Failed to load functions", e);
    }
  };

  /** Create (or reuse) the never-expiring share link and hand its URL back to the dialog. */
  const createShareLinkUrl = async (target: ShareTarget): Promise<string | null> => {
    try {
      const res = await fetchWithAuth(`${API_BASE}/api/content-library/share-links`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          target.kind === "folder"
            ? { category_id: target.categoryId }
            : { item_ids: target.itemIds }
        ),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body?.data?.url) {
        toast({
          title:
            (typeof body?.detail === "string" && body.detail) ||
            "Couldn't create share link",
          variant: "destructive",
        });
        return null;
      }
      // Refresh share counts quietly: no loading state, so the page doesn't flash or reload.
      if (hasUploadAccess) {
        loadCategories();
        loadItems({ silent: true });
      }
      return body.data.url as string;
    } catch {
      toast({ title: "Couldn't create share link", variant: "destructive" });
      return null;
    }
  };

  const saveFolderAccess = async (
    categoryId: string,
    functionIds: string[]
  ): Promise<boolean> => {
    try {
      const res = await fetchWithAuth(
        `${API_BASE}/api/content-library/categories/${categoryId}/access`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ function_ids: functionIds }),
        }
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast({
          title: typeof err.detail === "string" ? err.detail : "Failed to update access",
          variant: "destructive",
        });
        return false;
      }
      setCategories((prev) =>
        prev.map((c) =>
          c.id === categoryId
            ? { ...c, function_ids: functionIds, restricted: functionIds.length > 0 }
            : c
        )
      );
      const name = categories.find((c) => c.id === categoryId)?.name ?? "Folder";
      toast({
        title:
          functionIds.length > 0
            ? `Access updated for "${name}"`
            : `"${name}" is now visible to everyone`,
      });
      return true;
    } catch {
      toast({ title: "Failed to update access", variant: "destructive" });
      return false;
    }
  };

  const openShareFolder = (cat: Category) =>
    setShareTarget({
      kind: "folder",
      categoryId: cat.id,
      name: cat.name,
      fileCount: items.filter((it) => it.category_id === cat.id).length,
    });

  const openShareFiles = (files: ContentItem[]) => {
    if (files.length === 0) return;
    setShareTarget({
      kind: "files",
      itemIds: files.map((f) => f.id),
      title: files.length === 1 ? files[0].title : `${files.length} files`,
    });
  };

  // The folder whose access rules govern what's being shared (null if files span folders).
  const shareAccessFolder: ShareAccessFolder | null = (() => {
    if (!shareTarget) return null;
    let categoryId: string | null = null;
    if (shareTarget.kind === "folder") {
      categoryId = shareTarget.categoryId;
    } else {
      const cats = new Set(
        shareTarget.itemIds.map((id) => items.find((it) => it.id === id)?.category_id)
      );
      if (cats.size === 1) categoryId = [...cats][0] ?? null;
    }
    const cat = categories.find((c) => c.id === categoryId);
    return cat
      ? {
          id: cat.id,
          name: cat.name,
          restricted: Boolean(cat.restricted),
          functionIds: cat.function_ids ?? [],
        }
      : null;
  })();

  const loadItems = async ({ silent = false }: { silent?: boolean } = {}) => {
    if (!silent) setLoading(true);
    try {
      const res = await fetchWithAuth(`${API_BASE}/api/content-library/items`);
      if (res.ok) {
        const data = await res.json();
        const fetchedItems: ContentItem[] = data.data || [];
        setItems(fetchedItems);
        if (!silent && typeof window !== "undefined") {
          const targetId = new URLSearchParams(window.location.search).get(
            "item"
          );
          if (targetId) {
            const matched = fetchedItems.find((it) => it.id === targetId);
            if (matched) setSelectedItem(matched);
          }
        }
      }
    } catch (e) {
      console.error("Failed to load items", e);
    } finally {
      if (!silent) setLoading(false);
    }
  };

  const openUploadModal = (
    initialFiles: File[] = [],
    folderNameFromDrop: string | null = null
  ) => {
    setUploadCategoryId(activeCategory || categories[0]?.id || "");
    if (initialFiles.length > 0) {
      const queued: UploadQueueItem[] = initialFiles.map((file, idx) => ({
        id: `${Date.now()}-${idx}-${file.name}`,
        file,
        title: file.name.replace(/\.[^/.]+$/, ""),
        description: "",
      }));
      setUploadQueue(queued);
      setActiveQueueId(queued[0].id);
    } else {
      setUploadQueue([]);
      setActiveQueueId(null);
    }
    setDroppedFolderName(folderNameFromDrop);
    setCreateFolderFromDrop(Boolean(!activeCategory && folderNameFromDrop));
    setUploadModalOpen(true);
  };

  const handleAddFilesToQueue = (
    files: File[],
    folderNameFromDrop: string | null = null
  ) => {
    const newItems: UploadQueueItem[] = files.map((file, idx) => ({
      id: `${Date.now()}-${idx}-${Math.random().toString(36).slice(2, 7)}`,
      file,
      title: file.name.replace(/\.[^/.]+$/, ""),
      description: "",
    }));
    setUploadQueue((prev) => {
      const next = [...prev, ...newItems];
      if (!activeQueueId && next.length > 0) {
        setActiveQueueId(next[0].id);
      }
      return next;
    });
    if (!activeQueueId && newItems.length > 0) {
      setActiveQueueId(newItems[0].id);
    }
    if (folderNameFromDrop && !activeCategory) {
      setDroppedFolderName(folderNameFromDrop);
      setCreateFolderFromDrop(true);
    }
  };

  const handleRemoveQueueItem = (id: string) => {
    setUploadQueue((prev) => {
      const next = prev.filter((q) => q.id !== id);
      if (activeQueueId === id) {
        setActiveQueueId(next[0]?.id || null);
      }
      return next;
    });
  };

  const handleUpdateQueueItem = (
    id: string,
    patch: Partial<Pick<UploadQueueItem, "title" | "description">>
  ) => {
    setUploadQueue((prev) =>
      prev.map((q) => (q.id === id ? { ...q, ...patch } : q))
    );
  };

  const handleOversizedFiles = (names: string[]) => {
    toast({
      title: `Skipped ${names.length} file${names.length !== 1 ? "s" : ""} exceeding the 50 MB limit`,
      description: names.slice(0, 3).join(", "),
      variant: "destructive",
    });
  };

  const handlePageDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    dragDepthRef.current = 0;
    setIsPageDragging(false);
    if (!hasUploadAccess || uploadModalOpen) return;

    const { files, folderName, oversizedNames } = await extractDroppedFiles(
      e.dataTransfer
    );
    if (oversizedNames.length > 0) handleOversizedFiles(oversizedNames);
    if (files.length > 0) {
      openUploadModal(files, folderName);
    }
  };

  const handleBulkOrSinglePublish = async () => {
    if (uploadQueue.length === 0) {
      toast({ title: "Please select at least one file.", variant: "destructive" });
      return;
    }

    let targetCategoryId = uploadCategoryId;

    // If an OS folder was dropped at root and user opted to create a folder with its name
    if (!activeCategory && droppedFolderName && createFolderFromDrop) {
      const existing = categories.find(
        (c) => c.name.toLowerCase() === droppedFolderName.trim().toLowerCase()
      );
      if (existing) {
        targetCategoryId = existing.id;
      } else {
        try {
          const catRes = await fetchWithAuth(
            `${API_BASE}/api/content-library/categories`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ name: droppedFolderName.trim() }),
            }
          );
          if (catRes.ok) {
            const catData = await catRes.json();
            if (catData.data?.id) {
              targetCategoryId = catData.data.id;
              setCategories((prev) =>
                [...prev, catData.data].sort((a, b) =>
                  a.name.localeCompare(b.name)
                )
              );
            }
          } else {
            toast({
              title: "Could not create folder from dropped directory",
              variant: "destructive",
            });
            return;
          }
        } catch {
          toast({
            title: "Network error creating folder",
            variant: "destructive",
          });
          return;
        }
      }
    }

    if (!targetCategoryId) {
      toast({
        title: "Please select a Target Folder.",
        variant: "destructive",
      });
      return;
    }

    setIsUploading(true);
    setUploadProgress({ current: 0, total: uploadQueue.length });

    let successCount = 0;
    for (let i = 0; i < uploadQueue.length; i++) {
      const entry = uploadQueue[i];
      setUploadProgress({ current: i + 1, total: uploadQueue.length });

      const formData = new FormData();
      formData.append("file", entry.file);
      formData.append("category_id", targetCategoryId);
      formData.append(
        "title",
        (entry.title || entry.file.name.replace(/\.[^/.]+$/, "")).trim()
      );
      formData.append("description", (entry.description || "").trim());

      try {
        const res = await fetchWithAuth(
          `${API_BASE}/api/content-library/upload`,
          {
            method: "POST",
            body: formData,
          }
        );
        if (res.ok) successCount++;
      } catch {
        // continue remaining uploads
      }
    }

    setIsUploading(false);
    setUploadProgress(null);

    if (successCount > 0) {
      toast({
        title:
          successCount === uploadQueue.length
            ? `Published ${successCount} asset${successCount !== 1 ? "s" : ""}`
            : `Published ${successCount} of ${uploadQueue.length} assets`,
      });
      setUploadQueue([]);
      setActiveQueueId(null);
      setDroppedFolderName(null);
      setCreateFolderFromDrop(false);
      setUploadModalOpen(false);
      loadItems();
    } else {
      toast({ title: "Upload failed", variant: "destructive" });
    }
  };

  const handleCreateFolder = async () => {
    const trimmed = newFolderName.trim();
    if (!trimmed) return;

    setIsCreatingFolder(true);
    try {
      const res = await fetchWithAuth(
        `${API_BASE}/api/content-library/categories`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: trimmed,
            function_ids: newFolderFunctionIds,
          }),
        }
      );

      if (res.ok) {
        const data = await res.json();
        if (data.data) {
          setCategories((prev) =>
            [...prev, data.data].sort((a, b) => a.name.localeCompare(b.name))
          );
        } else {
          await loadCategories();
        }
        toast({ title: `Folder "${trimmed}" created` });
        setNewFolderName("");
        setNewFolderFunctionIds([]);
        setFolderModalOpen(false);
      } else {
        const err = await res.json().catch(() => ({}));
        toast({
          title: err.detail || "Failed to create folder",
          variant: "destructive",
        });
      }
    } catch {
      toast({ title: "Failed to create folder", variant: "destructive" });
    } finally {
      setIsCreatingFolder(false);
    }
  };

  const executeSingleDelete = async (itemId: string) => {
    try {
      const res = await fetchWithAuth(
        `${API_BASE}/api/content-library/items/${itemId}`,
        { method: "DELETE" }
      );
      if (res.ok) {
        toast({ title: "File deleted" });
        setItems((prev) => prev.filter((i) => i.id !== itemId));
        setSelectedIds((prev) => prev.filter((id) => id !== itemId));
        setSelectedItem(null);
      } else {
        toast({ title: "Failed to delete file", variant: "destructive" });
      }
    } catch {
      toast({ title: "Failed to delete file", variant: "destructive" });
    } finally {
      setDeleteConfirmTarget(null);
    }
  };

  const toggleSelectMode = () => {
    setSelectMode((prev) => !prev);
    setSelectedIds([]);
  };

  const toggleSelectedId = (id: string) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const selectedFileItems = activeCategory
    ? items.filter((it) => selectedIds.includes(it.id))
    : [];

  const selectedFoldersFileCount = !activeCategory
    ? items.filter((it) => selectedIds.includes(it.category_id)).length
    : 0;

  const handleBulkDownload = () => {
    if (selectedFileItems.length === 0) return;
    selectedFileItems.forEach((it) => {
      if (it.file_url) {
        window.open(it.file_url, "_blank", "noopener,noreferrer");
      }
    });
    toast({
      title: `Opened ${selectedFileItems.length} file${
        selectedFileItems.length !== 1 ? "s" : ""
      } for download`,
    });
  };

  const executeBulkFileDelete = async () => {
    if (selectedFileItems.length === 0) {
      setDeleteConfirmTarget(null);
      return;
    }

    setIsBulkBusy(true);
    try {
      const results = await Promise.all(
        selectedFileItems.map((it) =>
          fetchWithAuth(`${API_BASE}/api/content-library/items/${it.id}`, {
            method: "DELETE",
          })
        )
      );
      const deletedIds = new Set(
        selectedFileItems
          .filter((_, idx) => results[idx].ok)
          .map((it) => it.id)
      );
      setItems((prev) => prev.filter((it) => !deletedIds.has(it.id)));
      setSelectedIds([]);
      toast({
        title: `Deleted ${deletedIds.size} file${
          deletedIds.size !== 1 ? "s" : ""
        }`,
      });
    } catch {
      toast({ title: "Bulk delete failed", variant: "destructive" });
    } finally {
      setIsBulkBusy(false);
      setDeleteConfirmTarget(null);
    }
  };

  const executeBulkFolderDelete = async () => {
    if (selectedIds.length === 0) {
      setDeleteConfirmTarget(null);
      return;
    }

    setIsBulkBusy(true);
    try {
      const targetFolderIds = [...selectedIds];
      const results = await Promise.all(
        targetFolderIds.map((catId) =>
          fetchWithAuth(`${API_BASE}/api/content-library/categories/${catId}`, {
            method: "DELETE",
          })
        )
      );
      const deletedFolderIds = new Set(
        targetFolderIds.filter((_, idx) => results[idx].ok)
      );
      setCategories((prev) =>
        prev.filter((cat) => !deletedFolderIds.has(cat.id))
      );
      setItems((prev) =>
        prev.filter((it) => !deletedFolderIds.has(it.category_id))
      );
      setSelectedIds([]);
      setSelectMode(false);
      toast({
        title: `Deleted ${deletedFolderIds.size} folder${
          deletedFolderIds.size !== 1 ? "s" : ""
        }`,
      });
    } catch {
      toast({ title: "Folder delete failed", variant: "destructive" });
    } finally {
      setIsBulkBusy(false);
      setDeleteConfirmTarget(null);
    }
  };

  const handleBulkMove = async () => {
    if (!moveTargetCategoryId || selectedFileItems.length === 0) return;
    setIsMovingItems(true);
    try {
      const results = await Promise.all(
        selectedFileItems.map((it) =>
          fetchWithAuth(`${API_BASE}/api/content-library/items/${it.id}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ category_id: moveTargetCategoryId }),
          })
        )
      );
      const movedIds = new Set(
        selectedFileItems
          .filter((_, idx) => results[idx].ok)
          .map((it) => it.id)
      );
      setItems((prev) =>
        prev.map((it) =>
          movedIds.has(it.id) ? { ...it, category_id: moveTargetCategoryId } : it
        )
      );
      toast({
        title: `Moved ${movedIds.size} file${movedIds.size !== 1 ? "s" : ""}`,
      });
      setMoveModalOpen(false);
      setMoveTargetCategoryId("");
      setSelectedIds([]);
    } catch {
      toast({ title: "Failed to move files", variant: "destructive" });
    } finally {
      setIsMovingItems(false);
    }
  };

  if (authLoading) {
    return (
      <div className="relative min-h-screen bg-[#F8FAFC] overflow-x-hidden pb-24">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          style={{
            backgroundImage: "radial-gradient(#CBD5E1 1px, transparent 1px)",
            backgroundSize: "24px 24px",
          }}
        />
        <div className="relative z-10 max-w-6xl mx-auto px-4 sm:px-6 pt-8 sm:pt-10">
          <div className="mb-6 flex items-center justify-between gap-4 min-h-[44px]">
            <Skeleton className="h-9 w-48 rounded-xl bg-slate-200/80" />
            <Skeleton className="h-10 w-24 rounded-xl bg-slate-200/80" />
          </div>
          <div className="mb-7 rounded-2xl border border-slate-200/90 bg-white/90 p-1.5 flex items-center gap-2">
            <Skeleton className="h-10 flex-1 rounded-xl bg-slate-100" />
            <Skeleton className="h-10 w-[150px] rounded-xl bg-slate-100" />
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-5">
            {Array.from({ length: 8 }).map((_, idx) => (
              <div key={idx} className="relative aspect-[240/196] w-full">
                <Skeleton className="absolute top-[1%] left-[3.3%] w-[36%] h-[16%] rounded-t-xl bg-slate-200/75" />
                <Skeleton className="absolute inset-x-[3.3%] top-[10%] bottom-[3%] rounded-[20px] bg-slate-200/80" />
                <div className="absolute bottom-[11%] left-[10%] right-[25%] space-y-2">
                  <Skeleton className="h-4 w-3/4 rounded-md bg-white/70" />
                  <Skeleton className="h-3 w-1/2 rounded-md bg-white/60" />
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  const getCategoryCount = (catId: string) =>
    items.filter((i) => i.category_id === catId).length;

  const activeCategoryObj = categories.find((c) => c.id === activeCategory);

  const filteredCategories = categories
    .filter((cat) => {
      if (!searchQuery.trim()) return true;
      const q = searchQuery.toLowerCase();
      const folderMatch = cat.name.toLowerCase().includes(q);
      const childMatch = items.some(
        (it) =>
          it.category_id === cat.id &&
          (it.title.toLowerCase().includes(q) ||
            (it.description && it.description.toLowerCase().includes(q)))
      );
      return folderMatch || childMatch;
    })
    .sort((a, b) => {
      if (sortBy === "az") return a.name.localeCompare(b.name);
      if (sortBy === "most_files")
        return getCategoryCount(b.id) - getCategoryCount(a.id);
      const ta = a.created_at ? new Date(a.created_at).getTime() : 0;
      const tb = b.created_at ? new Date(b.created_at).getTime() : 0;
      return tb - ta;
    });

  const displayedItems = items
    .filter((i) => (!activeCategory ? true : i.category_id === activeCategory))
    .filter((i) => {
      if (!searchQuery.trim()) return true;
      const q = searchQuery.toLowerCase();
      return (
        i.title.toLowerCase().includes(q) ||
        (i.description && i.description.toLowerCase().includes(q))
      );
    })
    .sort((a, b) => {
      if (sortBy === "az") return a.title.localeCompare(b.title);
      return (
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
      );
    });

  const visibleSelectableIds = activeCategory
    ? displayedItems.map((it) => it.id)
    : filteredCategories.map((c) => c.id);

  const allVisibleSelected =
    visibleSelectableIds.length > 0 &&
    visibleSelectableIds.every((id) => selectedIds.includes(id));

  const handleToggleSelectAll = () => {
    if (allVisibleSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(visibleSelectableIds);
    }
  };

  return (
    <TooltipProvider delayDuration={250}>
    <div
      className="relative min-h-screen bg-[#F8FAFC] overflow-x-hidden pb-24"
      onDrop={handlePageDrop}
    >
      {/* Neutral Dot-Grid Texture */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{
          backgroundImage: "radial-gradient(#CBD5E1 1px, transparent 1px)",
          backgroundSize: "24px 24px",
        }}
      />

      {/* Full-Page Drag-and-Drop Overlay */}
      {isPageDragging && hasUploadAccess && !uploadModalOpen && (
        <div
          className="fixed inset-0 z-40 bg-blue-600/10 backdrop-blur-[2px] flex items-center justify-center p-6 pointer-events-none"
        >
          <div className="rounded-[28px] border-2 border-dashed border-blue-500 bg-white/95 px-10 py-8 text-center shadow-xl">
            <div className="w-12 h-12 mx-auto mb-3 rounded-full bg-blue-50 text-blue-600 flex items-center justify-center">
              <Upload className="w-5 h-5" strokeWidth={1.75} />
            </div>
            <p className="text-base font-bold text-slate-900">
              {activeCategory
                ? `Drop files or folder to upload into "${activeCategoryObj?.name}"`
                : "Drop files or a folder to upload"}
            </p>
            <p className="text-xs text-slate-500 mt-1">
              Supports single or bulk upload (up to 50 MB per file)
            </p>
          </div>
        </div>
      )}

      <div className="relative z-10 max-w-6xl mx-auto px-4 sm:px-6 pt-8 sm:pt-10">
        {/* Main Title Bar */}
        <header className="mb-6 flex flex-wrap items-center justify-between gap-4 min-h-[44px]">
          <div className="flex items-center gap-3 min-w-0">
            {activeCategory && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    type="button"
                    variant="outline"
                    size="icon"
                    onClick={() => {
                      setActiveCategory(null);
                      setSelectMode(false);
                      setSelectedIds([]);
                    }}
                    className="w-9 h-9 rounded-full border-slate-200 bg-white/90 hover:border-blue-300 hover:bg-blue-50 text-slate-700 shrink-0 shadow-2xs"
                    aria-label="Back to Content Library"
                  >
                    <ArrowLeft className="w-4 h-4" strokeWidth={1.75} />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>Back to Content Library</TooltipContent>
              </Tooltip>
            )}

            <h1 className="text-2xl sm:text-3xl font-bold text-slate-900 tracking-tight flex items-center gap-1.5 min-w-0">
              {activeCategory ? (
                <>
                  <button
                    type="button"
                    onClick={() => {
                      setActiveCategory(null);
                      setSelectMode(false);
                      setSelectedIds([]);
                    }}
                    className="text-slate-400 hover:text-blue-600 transition-colors shrink-0"
                  >
                    Content Library
                  </button>
                  <ChevronRight
                    className="w-5 h-5 text-slate-300 shrink-0"
                    strokeWidth={2}
                  />
                  <span className="truncate">
                    {activeCategoryObj?.name || "Folder"}
                  </span>
                </>
              ) : (
                <span>Content Library</span>
              )}
            </h1>
          </div>

          {/* Right Header Slot:
              - At root: morphing Select -> Folder Action Pill
              - Inside folder: morphing + Upload -> File Action Pill when checkboxes are checked */}
          <div className="flex items-center justify-end shrink-0">
            <motion.div
              layout
              transition={{ type: "spring", stiffness: 420, damping: 32 }}
              className="origin-right"
            >
              <AnimatePresence mode="popLayout" initial={false}>
                {!activeCategory ? (
                  !selectMode ? (
                    <motion.div
                      key="root-select-btn"
                      layout
                      initial={{ opacity: 0, scale: 0.96 }}
                      animate={{ opacity: 1, scale: 1 }}
                      exit={{ opacity: 0, scale: 0.96 }}
                      transition={{ duration: 0.15 }}
                      className="origin-right"
                    >
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            type="button"
                            variant="outline"
                            onClick={toggleSelectMode}
                            className="h-10 rounded-xl border-slate-200 bg-white/90 text-slate-700 hover:border-blue-300 hover:text-blue-700 hover:bg-white text-xs sm:text-sm font-semibold gap-2 shadow-2xs px-4"
                          >
                            <CheckSquare className="w-4 h-4" strokeWidth={1.75} />
                            Select
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>Select folders to manage</TooltipContent>
                      </Tooltip>
                    </motion.div>
                  ) : (
                    <motion.div
                      key="root-select-pill"
                      layout
                      initial={{ opacity: 0, scale: 0.96 }}
                      animate={{ opacity: 1, scale: 1 }}
                      exit={{ opacity: 0, scale: 0.96 }}
                      transition={{ duration: 0.16 }}
                      className="origin-right flex flex-wrap items-center gap-1.5 rounded-xl border border-blue-200 bg-white/95 backdrop-blur-md p-1 shadow-sm"
                    >
                      <Badge className="rounded-lg bg-blue-600 text-white font-semibold px-2.5 py-1 text-xs">
                        {selectedIds.length}
                      </Badge>

                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={handleToggleSelectAll}
                        disabled={visibleSelectableIds.length === 0}
                        className="h-8 rounded-lg text-xs font-semibold text-slate-700 hover:text-blue-700 hover:bg-blue-50 px-2.5"
                      >
                        {allVisibleSelected ? "None" : "All"}
                      </Button>

                      {hasUploadAccess && (
                        <Tooltip>
                          <TooltipTrigger asChild>
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              disabled={isBulkBusy || selectedIds.length === 0}
                              onClick={() =>
                                setDeleteConfirmTarget({ type: "bulk_folders" })
                              }
                              className="h-8 rounded-lg text-xs font-semibold text-red-600 hover:text-red-700 hover:bg-red-50 gap-1.5 px-2.5"
                            >
                              {isBulkBusy ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : (
                                <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                              )}
                              Delete
                            </Button>
                          </TooltipTrigger>
                          <TooltipContent>Delete selected folders and their files</TooltipContent>
                        </Tooltip>
                      )}

                      <Separator
                        orientation="vertical"
                        className="h-5 bg-slate-200"
                      />

                      <Button
                        type="button"
                        size="sm"
                        onClick={toggleSelectMode}
                        className="h-8 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold gap-1 px-3"
                      >
                        <Check className="w-3.5 h-3.5" strokeWidth={2} />
                        Done
                      </Button>
                    </motion.div>
                  )
                ) : selectedIds.length === 0 ? (
                  (
                    <motion.div
                      key="folder-upload-btn"
                      layout
                      initial={{ opacity: 0, scale: 0.96 }}
                      animate={{ opacity: 1, scale: 1 }}
                      exit={{ opacity: 0, scale: 0.96 }}
                      transition={{ duration: 0.15 }}
                      className="origin-right flex items-center gap-2"
                    >
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => {
                          const cat = categories.find((c) => c.id === activeCategory);
                          if (cat) openShareFolder(cat);
                        }}
                        className="h-10 rounded-xl border-slate-200 text-slate-700 text-xs sm:text-sm font-semibold gap-1.5 px-4"
                      >
                        <Link2 className="w-4 h-4" strokeWidth={1.75} />
                        {hasUploadAccess ? "Share & access" : "Share folder"}
                      </Button>
                      {hasUploadAccess && (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            type="button"
                            onClick={() => openUploadModal()}
                            className="h-10 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs sm:text-sm font-semibold gap-1.5 shadow-2xs px-4"
                          >
                            <Plus className="w-4 h-4" strokeWidth={2} />
                            Upload
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>Upload files or drop a folder</TooltipContent>
                      </Tooltip>
                      )}
                    </motion.div>
                  )
                ) : (
                  <motion.div
                    key="folder-action-pill"
                    layout
                    initial={{ opacity: 0, scale: 0.96 }}
                    animate={{ opacity: 1, scale: 1 }}
                    exit={{ opacity: 0, scale: 0.96 }}
                    transition={{ duration: 0.16 }}
                    className="origin-right flex flex-wrap items-center gap-1.5 rounded-xl border border-blue-200 bg-white/95 backdrop-blur-md p-1 shadow-sm"
                  >
                    <Badge className="rounded-lg bg-blue-600 text-white font-semibold px-2.5 py-1 text-xs">
                      {selectedIds.length}
                    </Badge>

                    {hasUploadAccess && (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            disabled={isBulkBusy}
                            onClick={() => {
                              setMoveTargetCategoryId("");
                              setMoveModalOpen(true);
                            }}
                            className="h-8 rounded-lg text-xs font-semibold text-slate-700 hover:text-blue-700 hover:bg-blue-50 gap-1.5 px-2.5"
                          >
                            <FolderInput className="w-3.5 h-3.5" strokeWidth={1.75} />
                            Move
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>Move selected files to another folder</TooltipContent>
                      </Tooltip>
                    )}

                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          disabled={isBulkBusy}
                          onClick={() => openShareFiles(selectedFileItems)}
                          className="h-8 rounded-lg text-xs font-semibold text-slate-700 hover:text-blue-700 hover:bg-blue-50 gap-1.5 px-2.5"
                        >
                          <Link2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                          Share
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>
                        {selectedFileItems.length > 1
                          ? "Get one link for all selected files"
                          : "Get a link to the selected file"}
                      </TooltipContent>
                    </Tooltip>

                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          disabled={isBulkBusy}
                          onClick={handleBulkDownload}
                          className="h-8 rounded-lg text-xs font-semibold text-slate-700 hover:text-blue-700 hover:bg-blue-50 gap-1.5 px-2.5"
                        >
                          <Download className="w-3.5 h-3.5" strokeWidth={1.75} />
                          Download
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>Download selected files</TooltipContent>
                    </Tooltip>

                    {hasUploadAccess && (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            disabled={isBulkBusy}
                            onClick={() =>
                              setDeleteConfirmTarget({ type: "bulk_files" })
                            }
                            className="h-8 rounded-lg text-xs font-semibold text-red-600 hover:text-red-700 hover:bg-red-50 gap-1.5 px-2.5"
                          >
                            {isBulkBusy ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                            )}
                            Delete
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent>Delete selected files</TooltipContent>
                      </Tooltip>
                    )}

                    <Separator
                      orientation="vertical"
                      className="h-5 bg-slate-200"
                    />

                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => setSelectedIds([])}
                          className="h-8 rounded-lg text-xs font-semibold text-slate-500 hover:text-slate-800 px-2.5"
                        >
                          Clear
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>Clear selection</TooltipContent>
                    </Tooltip>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          </div>
        </header>

        {/* Unified Search & Sort Bar */}
        <div className="mb-7 rounded-2xl border border-slate-200/90 bg-white/90 backdrop-blur-md p-1.5 shadow-2xs flex flex-wrap items-center gap-1.5">
          <div className="relative flex-1 min-w-[220px]">
            <Search
              className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400"
              strokeWidth={1.75}
            />
            <Input
              type="text"
              placeholder={
                activeCategory ? "Search files..." : "Search folders or files..."
              }
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="border-0 bg-transparent shadow-none pl-10 pr-9 h-10 text-sm text-slate-800 placeholder:text-slate-400 focus-visible:ring-0"
            />
            {searchQuery && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    onClick={() => setSearchQuery("")}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-full text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors"
                    aria-label="Clear search"
                  >
                    <X className="w-3.5 h-3.5" strokeWidth={1.75} />
                  </button>
                </TooltipTrigger>
                <TooltipContent>Clear search</TooltipContent>
              </Tooltip>
            )}
          </div>

          <Separator
            orientation="vertical"
            className="hidden sm:block h-6 bg-slate-200"
          />

          <Select
            value={sortBy}
            onValueChange={(val) => setSortBy(val as SortOption)}
          >
            <SelectTrigger className="w-[150px] h-10 rounded-xl border-slate-200/80 bg-slate-50/70 text-xs sm:text-sm font-medium text-slate-700 focus:ring-blue-500/20">
              <div className="flex items-center gap-1.5">
                <ArrowUpDown
                  className="w-3.5 h-3.5 text-slate-400 shrink-0"
                  strokeWidth={1.75}
                />
                <SelectValue />
              </div>
            </SelectTrigger>
            <SelectContent className="rounded-xl origin-top-right">
              <SelectItem value="newest" className="rounded-lg">
                Newest
              </SelectItem>
              <SelectItem value="az" className="rounded-lg">
                A–Z
              </SelectItem>
              {!activeCategory && (
                <SelectItem value="most_files" className="rounded-lg">
                  Most Files
                </SelectItem>
              )}
            </SelectContent>
          </Select>
        </div>

        {/* Main Content Area */}
        {loading ? (
          !activeCategory ? (
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-5">
              {Array.from({ length: 8 }).map((_, idx) => (
                <div key={idx} className="relative aspect-[240/196] w-full">
                  <Skeleton className="absolute top-[1%] left-[3.3%] w-[36%] h-[16%] rounded-t-xl bg-slate-200/75" />
                  <Skeleton className="absolute inset-x-[3.3%] top-[10%] bottom-[3%] rounded-[20px] bg-slate-200/80" />
                  <div className="absolute bottom-[11%] left-[10%] right-[25%] space-y-2">
                    <Skeleton className="h-4 w-3/4 rounded-md bg-white/70" />
                    <Skeleton className="h-3 w-1/2 rounded-md bg-white/60" />
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="rounded-2xl border border-slate-200/90 bg-white/95 backdrop-blur-md shadow-xs overflow-hidden">
              <Table>
                <TableHeader className="bg-slate-50/80">
                  <TableRow className="border-slate-200/80 hover:bg-transparent">
                    <TableHead className="w-11 pl-4">
                      <Skeleton className="h-4 w-4 rounded bg-slate-200" />
                    </TableHead>
                    <TableHead className="text-xs font-semibold text-slate-500">
                      Name
                    </TableHead>
                    <TableHead className="hidden md:table-cell text-xs font-semibold text-slate-500">
                      Description
                    </TableHead>
                    <TableHead className="text-xs font-semibold text-slate-500 w-24">
                      Type
                    </TableHead>
                    <TableHead className="hidden sm:table-cell text-xs font-semibold text-slate-500 w-24">
                      Size
                    </TableHead>
                    <TableHead className="hidden sm:table-cell text-xs font-semibold text-slate-500 w-32 text-right pr-5">
                      Date Added
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {Array.from({ length: 6 }).map((_, idx) => (
                    <TableRow key={idx} className="border-slate-100 hover:bg-transparent">
                      <TableCell className="pl-4">
                        <Skeleton className="h-4 w-4 rounded bg-slate-200" />
                      </TableCell>
                      <TableCell className="py-3.5">
                        <div className="flex items-center gap-3">
                          <Skeleton className="w-9 h-9 rounded-lg bg-slate-200 shrink-0" />
                          <Skeleton className="h-4 w-44 rounded-md bg-slate-200" />
                        </div>
                      </TableCell>
                      <TableCell className="hidden md:table-cell">
                        <Skeleton className="h-3.5 w-48 rounded-md bg-slate-100" />
                      </TableCell>
                      <TableCell>
                        <Skeleton className="h-5 w-12 rounded-md bg-slate-200" />
                      </TableCell>
                      <TableCell className="hidden sm:table-cell">
                        <Skeleton className="h-3.5 w-14 rounded-md bg-slate-100" />
                      </TableCell>
                      <TableCell className="hidden sm:table-cell text-right pr-5">
                        <Skeleton className="h-3.5 w-20 rounded-md bg-slate-100 ml-auto" />
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )
        ) : !activeCategory ? (
          /* DIRECTORY VIEW (Scroll Snap Grid) */
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-5 snap-y snap-proximity">
            {hasUploadAccess && (
              <AddNewFolderCard
                onUploadAsset={() => openUploadModal()}
                onCreateFolder={() => setFolderModalOpen(true)}
              />
            )}

            {filteredCategories.map((cat) => (
              <FolderCard
                key={cat.id}
                id={cat.id}
                name={cat.name}
                fileCount={getCategoryCount(cat.id)}
                selectMode={selectMode}
                selected={selectedIds.includes(cat.id)}
                restricted={cat.restricted}
                shareCount={hasUploadAccess ? cat.share_count ?? 0 : undefined}
                onShare={() => openShareFolder(cat)}
                canManageAccess={hasUploadAccess}
                onClick={() => {
                  if (selectMode) {
                    toggleSelectedId(cat.id);
                  } else {
                    setActiveCategory(cat.id);
                    setSelectedIds([]);
                  }
                }}
              />
            ))}

            {filteredCategories.length === 0 && (
              <div className="col-span-full py-12 text-center border-2 border-dashed border-slate-200 rounded-2xl bg-white/60">
                <p className="text-slate-500 text-sm">
                  {searchQuery
                    ? "No folders match your search."
                    : "No folders found."}
                </p>
              </div>
            )}
          </div>
        ) : (
          /* INSIDE A FOLDER: TABLE LIST VIEW WITH ALWAYS-ON CHECKBOXES */
          <div className="rounded-2xl border border-slate-200/90 bg-white/95 backdrop-blur-md shadow-xs overflow-hidden">
            {displayedItems.length === 0 ? (
              <div className="py-16 text-center">
                <p className="text-slate-500 text-sm font-medium">
                  {searchQuery
                    ? "No files match your search."
                    : "This folder is empty. Drag & drop files or a folder here to upload."}
                </p>
                {hasUploadAccess && !searchQuery && (
                  <Button
                    type="button"
                    onClick={() => openUploadModal()}
                    className="mt-4 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold gap-1.5"
                  >
                    <Plus className="w-3.5 h-3.5" strokeWidth={2} />
                    Upload
                  </Button>
                )}
              </div>
            ) : (
              <div className="max-h-[68vh] overflow-y-auto snap-y snap-proximity">
                <Table>
                  <TableHeader className="bg-slate-50/80 sticky top-0 z-10 backdrop-blur-sm">
                    <TableRow className="border-slate-200/80 hover:bg-transparent">
                      <TableHead className="w-11 pl-4">
                        <Checkbox
                          checked={allVisibleSelected}
                          onCheckedChange={handleToggleSelectAll}
                          aria-label="Select all files"
                          className="border-slate-300 data-[state=checked]:bg-blue-600 data-[state=checked]:border-blue-600"
                        />
                      </TableHead>
                      <TableHead className="text-xs font-semibold text-slate-500">
                        Name
                      </TableHead>
                      <TableHead className="hidden md:table-cell text-xs font-semibold text-slate-500">
                        Description
                      </TableHead>
                      <TableHead className="text-xs font-semibold text-slate-500 w-24">
                        Type
                      </TableHead>
                      <TableHead className="hidden sm:table-cell text-xs font-semibold text-slate-500 w-24">
                        Size
                      </TableHead>
                      <TableHead className="hidden sm:table-cell text-xs font-semibold text-slate-500 w-32 text-right pr-5">
                        Date Added
                      </TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {displayedItems.map((item) => {
                      const isSelected = selectedIds.includes(item.id);
                      const badge = getFileBadge(item.file_type, item.file_url);
                      const sizeLabel = formatFileSize(item.file_size);

                      return (
                        <TableRow
                          key={item.id}
                          onClick={() => setSelectedItem(item)}
                          className={`snap-start cursor-pointer border-slate-100 transition-colors ${
                            isSelected
                              ? "bg-blue-50/70 hover:bg-blue-50"
                              : "hover:bg-slate-50/80"
                          }`}
                        >
                          <TableCell
                            className="pl-4"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <Checkbox
                              checked={isSelected}
                              onCheckedChange={() => toggleSelectedId(item.id)}
                              aria-label={`Select ${item.title}`}
                              className="border-slate-300 data-[state=checked]:bg-blue-600 data-[state=checked]:border-blue-600"
                            />
                          </TableCell>

                          <TableCell className="py-3.5">
                            <div className="flex items-center gap-3 min-w-0">
                              <div className="w-9 h-9 rounded-lg bg-slate-50 border border-slate-200/70 flex items-center justify-center shrink-0">
                                {getFileIcon(item.file_type)}
                              </div>
                              <span className="font-semibold text-slate-900 text-sm truncate max-w-[220px] sm:max-w-[300px]">
                                {item.title}
                              </span>
                            </div>
                          </TableCell>

                          <TableCell className="hidden md:table-cell text-xs text-slate-500 max-w-[260px] truncate">
                            {item.description || "—"}
                          </TableCell>

                          <TableCell>
                            <Badge
                              variant="secondary"
                              className="rounded-md bg-slate-100 text-slate-700 font-semibold text-[11px] px-2 py-0.5"
                            >
                              {badge}
                            </Badge>
                          </TableCell>

                          <TableCell className="hidden sm:table-cell text-xs text-slate-500 font-medium tabular-nums">
                            {sizeLabel}
                            {hasUploadAccess && typeof item.share_count === "number" && (
                              <span
                                className="block text-[10px] font-medium text-slate-400"
                                title="Share links that include this file"
                              >
                                Shared {item.share_count}×
                              </span>
                            )}
                          </TableCell>

                          <TableCell className="hidden sm:table-cell text-xs text-slate-500 text-right pr-5 tabular-nums">
                            {new Date(item.created_at).toLocaleDateString()}
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Upload Asset Split Modal (Single & Bulk + Folder Drop) */}
      <UploadAssetModal
        open={uploadModalOpen}
        onClose={() => {
          setUploadModalOpen(false);
          setUploadQueue([]);
          setActiveQueueId(null);
          setDroppedFolderName(null);
          setCreateFolderFromDrop(false);
        }}
        categories={categories}
        queue={uploadQueue}
        activeQueueId={activeQueueId}
        onSelectQueueItem={setActiveQueueId}
        onAddFiles={handleAddFilesToQueue}
        onRemoveQueueItem={handleRemoveQueueItem}
        onUpdateQueueItem={handleUpdateQueueItem}
        uploadCategoryId={uploadCategoryId}
        onCategoryChange={setUploadCategoryId}
        droppedFolderName={droppedFolderName}
        createFolderFromDrop={createFolderFromDrop}
        onToggleCreateFolderFromDrop={setCreateFolderFromDrop}
        isAtRoot={!activeCategory}
        isUploading={isUploading}
        uploadProgress={uploadProgress}
        onPublish={handleBulkOrSinglePublish}
        onOversizedFiles={handleOversizedFiles}
        getFileIcon={getFileIcon}
      />

      {/* Create Folder Modal */}
      <CreateFolderModal
        open={folderModalOpen}
        onClose={() => setFolderModalOpen(false)}
        folderName={newFolderName}
        onFolderNameChange={setNewFolderName}
        isCreating={isCreatingFolder}
        onCreate={handleCreateFolder}
        functions={functions}
        selectedFunctionIds={newFolderFunctionIds}
        onSelectedFunctionIdsChange={setNewFolderFunctionIds}
      />

      {/* Share & manage access (link + who can open it) */}
      <ShareAccessModal
        target={shareTarget}
        onClose={() => setShareTarget(null)}
        folder={shareAccessFolder}
        canManage={hasUploadAccess}
        functions={functions}
        onCreateLink={createShareLinkUrl}
        onSaveAccess={saveFolderAccess}
      />

      {/* Move Selected Items Modal */}
      <MoveItemsModal
        open={moveModalOpen}
        onClose={() => setMoveModalOpen(false)}
        selectedCount={selectedFileItems.length}
        categories={categories.filter((c) => c.id !== activeCategory)}
        targetCategoryId={moveTargetCategoryId}
        onTargetCategoryChange={setMoveTargetCategoryId}
        isMoving={isMovingItems}
        onConfirmMove={handleBulkMove}
      />

      {/* Delete Confirmation AlertDialog */}
      <AlertDialog
        open={Boolean(deleteConfirmTarget)}
        onOpenChange={(open) => !open && setDeleteConfirmTarget(null)}
      >
        <AlertDialogContent className="rounded-[28px] p-5 border-slate-200 origin-center">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-base font-bold text-slate-900">
              {deleteConfirmTarget?.type === "bulk_folders"
                ? `Delete ${selectedIds.length} selected folder${
                    selectedIds.length !== 1 ? "s" : ""
                  }?`
                : deleteConfirmTarget?.type === "bulk_files"
                ? `Delete ${selectedFileItems.length} selected file${
                    selectedFileItems.length !== 1 ? "s" : ""
                  }?`
                : `Delete "${deleteConfirmTarget?.title}"?`}
            </AlertDialogTitle>
            <AlertDialogDescription className="text-xs sm:text-sm text-slate-500">
              {deleteConfirmTarget?.type === "bulk_folders"
                ? selectedFoldersFileCount > 0
                  ? `This permanently deletes the selected folder${
                      selectedIds.length !== 1 ? "s" : ""
                    } and ${selectedFoldersFileCount} file${
                      selectedFoldersFileCount !== 1 ? "s" : ""
                    } inside. This cannot be undone.`
                  : "This permanently deletes the selected empty folder(s). This cannot be undone."
                : "This action permanently removes the file(s) from the Content Library and storage. This cannot be undone."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="rounded-xl border-slate-200">
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                if (deleteConfirmTarget?.type === "bulk_folders") {
                  executeBulkFolderDelete();
                } else if (deleteConfirmTarget?.type === "bulk_files") {
                  executeBulkFileDelete();
                } else if (deleteConfirmTarget?.type === "single") {
                  executeSingleDelete(deleteConfirmTarget.itemId);
                }
              }}
              className="rounded-xl bg-red-600 hover:bg-red-700 text-white font-semibold"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Redesigned File Preview Modal */}
      <FilePreviewModal
        item={selectedItem}
        onClose={() => setSelectedItem(null)}
        hasUploadAccess={hasUploadAccess}
        onShare={(item) => openShareFiles(items.filter((it) => it.id === item.id))}
        onRequestDelete={(item) =>
          setDeleteConfirmTarget({
            type: "single",
            itemId: item.id,
            title: item.title,
          })
        }
        getFileIcon={getFileIcon}
        getFileBadge={getFileBadge}
        formatFileSize={formatFileSize}
      />
    </div>
    </TooltipProvider>
  );
}
