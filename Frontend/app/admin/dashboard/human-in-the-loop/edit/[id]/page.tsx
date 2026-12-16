'use client'

import React, { useState, useEffect, useRef } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { supabaseAdmin as supabase } from '@/lib/supabase';
import { useAuth } from '@/contexts/auth-context';
import { ArrowLeft, Eye, GitCompare, Edit3, Sparkles, ShieldAlert, Lock, XCircle, AlertTriangle, CheckCircle, FileText, Upload, UserCheck, Clock, History, Image as ImageIcon, Video, Music2, Link2, ChevronLeft, ChevronRight, Download, Globe, ChevronDown, Check } from 'lucide-react';
import clsx from 'clsx';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import EmployeeNavigation from '@/components/employee-navigation';
import { fetchWithAuth } from '@/lib/fetch-with-auth';
import { MediaAwareHtml, buildMediaEmbedMarkup, type ModuleMediaType } from '@/lib/module-media-embeds';
import jsPDF from 'jspdf';

interface TrainingModule {
  module_id: string;
  title: string;
  description: string;
  review_stage: string;
  created_at: string;
  reviewer_id: string;
  uploaded_by: string;
}

interface ProcessedModule {
  processed_module_id: string;
  original_module_id: string;
  title: string;
  content: string;
  section_type: string;
  order_index: number;
  created_at: string;
}

interface ContentHistory {
  content_generation_history_id: string;
  processed_module_id: string;
  original_module_id: string;
  content: string;
  status: string;
  created_at: string;
}

const API_BASE = process.env.NEXT_PUBLIC_BACKEND_URL;
const DEFAULT_MAX_VIDEO_UPLOAD_MB = 50;

const SUPPORTED_LANGUAGES = [
  { code: 'en', name: 'English' },
  { code: 'hi', name: 'Hindi' },
  { code: 'de', name: 'German' },
  { code: 'ru', name: 'Russian' },
  { code: 'fr', name: 'French' },
  { code: 'it', name: 'Italian' },
  { code: 'es', name: 'Spanish' },
  { code: 'pl', name: 'Polish' },
  { code: 'uk', name: 'Ukrainian' },
  { code: 'ro', name: 'Romanian' },
  { code: 'nl', name: 'Dutch' },
] as const;

type SupportedLanguage = typeof SUPPORTED_LANGUAGES[number]['code'];
const MAX_VIDEO_UPLOAD_MB = Number(process.env.NEXT_PUBLIC_MODULE_MEDIA_MAX_UPLOAD_MB || DEFAULT_MAX_VIDEO_UPLOAD_MB);
const TRAINING_MODULE_REVIEW_COLUMNS = 'module_id, title, description, review_stage, created_at, reviewer_id, uploaded_by';
const PROCESSED_MODULE_REVIEW_COLUMNS = 'processed_module_id, original_module_id, title, content, section_type, order_index, created_at';
const DEFAULT_MAX_IMAGE_UPLOAD_MB = 5;
const DEFAULT_MAX_AUDIO_UPLOAD_MB = 25;
const MAX_IMAGE_UPLOAD_MB = Number(process.env.NEXT_PUBLIC_MODULE_MEDIA_MAX_IMAGE_UPLOAD_MB || DEFAULT_MAX_IMAGE_UPLOAD_MB);
const MAX_AUDIO_UPLOAD_MB = Number(process.env.NEXT_PUBLIC_MODULE_MEDIA_MAX_AUDIO_UPLOAD_MB || DEFAULT_MAX_AUDIO_UPLOAD_MB);

const fetchUserByEmail = async (email: string | null) => {
  if(!email) return null;
  try{
    const res = await fetchWithAuth(`${API_BASE}/api/users/by-email/${encodeURIComponent(email)}`);
    if (!res.ok) return null;
    const payload = await res.json();
    let u = payload?.user ?? payload;
    if (Array.isArray(u)) u = u[0];
    return u || null;
  } catch(e) {
    console.error("Error fetching user by email:", e);
    return null;
  }
};

const formatFileSize = (bytes: number) => {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} bytes`;
};

export default function EditModulePage() {
  const params = useParams();
  const router = useRouter();
  const { user,loading:authLoading } = useAuth();
  const moduleId = params.id as string;

  const [module, setModule] = useState<TrainingModule | null>(null);
  const [subModules, setSubModules] = useState<ProcessedModule[]>([]);
  const [selectedSubModule, setSelectedSubModule] = useState<ProcessedModule | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeView, setActiveView] = useState<'edit' | 'diff' | 'final'>('edit');
  const [isEditing, setIsEditing] = useState(false);
  const [editedContent, setEditedContent] = useState('');
  const [hasUnsavedChanges, setHasUnsavedChanges] = useState(false);
  const [currentUserId, setCurrentUserId] = useState<string | null>(null);
  const [userRole, setUserRole] = useState<'uploader' | 'reviewer' | 'both' | null>(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [isAuthorized, setIsAuthorized] = useState(false);

  // Version control state
  const [pendingHistoryMap, setPendingHistoryMap] = useState<Record<string, ContentHistory>>({});
  const [hasPendingReview, setHasPendingReview] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [isUploadingVideo, setIsUploadingVideo] = useState(false);
  const [isUploadingImage, setIsUploadingImage] = useState(false);
  const [isUploadingAudio, setIsUploadingAudio] = useState(false);
  const [isExportingPdf, setIsExportingPdf] = useState(false);
  const [activeMediaMenu, setActiveMediaMenu] = useState<ModuleMediaType | null>(null);
  const [isMediaPanelCollapsed, setIsMediaPanelCollapsed] = useState(true);
  const [showFindReplace, setShowFindReplace] = useState(false);
  const [findText, setFindText] = useState('');
  const [replaceText, setReplaceText] = useState('');
  const [findCaseSensitive, setFindCaseSensitive] = useState(false);
  const [findReplaceBusy, setFindReplaceBusy] = useState(false);
  const [findReplaceStatus, setFindReplaceStatus] = useState<string | null>(null);
  const [selectedMediaElement, setSelectedMediaElement] = useState<HTMLElement | null>(null);
  const [selectedMediaPos, setSelectedMediaPos] = useState<{ top: number; left: number } | null>(null);
  const [showStudioPreview, setShowStudioPreview] = useState(false);
  const [studioPreviewTab, setStudioPreviewTab] = useState<string>('overview');

  // Translation UI state
  const [language, setLanguage] = useState<SupportedLanguage>('en');
  const [translatedContent, setTranslatedContent] = useState('');
  const [translating, setTranslating] = useState(false);
  const [isLangDropdownOpen, setIsLangDropdownOpen] = useState(false);
  const langDropdownRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (langDropdownRef.current && !langDropdownRef.current.contains(event.target as Node)) {
        setIsLangDropdownOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
    };
  }, []);

  const contentEditableRef = useRef<HTMLDivElement>(null);
  const videoUploadInputRef = useRef<HTMLInputElement>(null);
  const imageUploadInputRef = useRef<HTMLInputElement>(null);
  const audioUploadInputRef = useRef<HTMLInputElement>(null);
  const savedSelectionRef = useRef<Range | null>(null);
  const uploadInsertMarkerIdRef = useRef<string | null>(null);
  const translationCacheRef = useRef<Record<string, string>>({});

  // Check authentication on mount
  useEffect(() => {
    checkAuth();
  }, []);

  // const {user,loading:authLoading,logout} = await useAuth();
  useEffect(() => {
    if (currentUserId && isAuthorized && moduleId) {
      fetchModuleAndSubModules();
    }
  }, [moduleId, currentUserId, isAuthorized]);

  useEffect(() => {
    if (selectedSubModule) {
      // If there's a pending review version for this sub-module, show that for reviewer
      const pending = pendingHistoryMap[selectedSubModule.processed_module_id];
      if (pending && (userRole === 'reviewer' || userRole === 'both')) {
        setEditedContent(pending.content);
      } else {
        setEditedContent(selectedSubModule.content || '');
      }
      setIsEditing(false);
      setHasUnsavedChanges(false);
    }
  }, [selectedSubModule, pendingHistoryMap, userRole]);

  useEffect(() => {
    if (activeView !== 'edit') return;
    const editor = contentEditableRef.current;
    if (!editor) return;
    if (document.activeElement === editor) return;

    // Sync editor content with state whenever editedContent or translation changes
    if (language === 'en') {
      if (editor.innerHTML !== editedContent) {
        editor.innerHTML = editedContent || '';
      }
      editor.contentEditable = 'true' as any;
    } else {
      if (editor.innerText !== translatedContent) {
        editor.innerText = translatedContent || '';
      }
      editor.contentEditable = 'false' as any;
    }
  }, [activeView, editedContent, selectedSubModule?.processed_module_id, userRole, hasPendingReview, loading, language, translatedContent]);


  // Translate selected sub-module when language === 'hi' or 'de'
  useEffect(() => {
    const doTranslate = async () => {
      if (language === 'en' || !selectedSubModule) {
        setTranslatedContent('');
        setTranslating(false);
        return;
      }

      try {
        setTranslating(true);
        const sourceHtml = pendingHistoryMap[selectedSubModule.processed_module_id]?.content || selectedSubModule.content || editedContent;
        const tmp = document.createElement('div');
        tmp.innerHTML = sourceHtml || '';
        const plain = (tmp.innerText || tmp.textContent || '').trim();
        if (!plain) {
          setTranslatedContent('');
          setTranslating(false);
          return;
        }

        const cacheKey = `${language}:${selectedSubModule.processed_module_id}:${plain.slice(0, 400)}`;
        const cachedTranslation = translationCacheRef.current[cacheKey];
        if (cachedTranslation) {
          setTranslatedContent(cachedTranslation);
          setTranslating(false);
          return;
        }

        const res = await fetch('/api/translate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: plain, target: language }),
        });

        if (!res.ok) {
          console.error('Translate failed', res.status);
          setTranslatedContent('');
          setTranslating(false);
          return;
        }

        const j = await res.json();
        const translatedText = j.translated || '';
        translationCacheRef.current[cacheKey] = translatedText;
        setTranslatedContent(translatedText);
      } catch (err) {
        console.error('Translate error', err);
        setTranslatedContent('');
      } finally {
        setTranslating(false);
      }
    };

    doTranslate();
  }, [language, selectedSubModule, pendingHistoryMap, editedContent]);

  useEffect(() => {
      if (!authLoading) {
        if (!user) router.push("/login");
        else checkAuth();
       
      }
    }, [user, authLoading, router]);
  const checkAuth = async () => {
    try {
      setAuthChecking(true);

      // // Check if user session exists
      // const { data: { session }, error: sessionError } = await supabase.auth.getSession();
      // console.log(user);
      if(!user?.email)return
     

      // Verify user exists and get their details
      const userData = await fetchUserByEmail(user.email);

      if (!userData) {
        console.error('User not found in database');
        router.push('/login');
        return;
      }

      setCurrentUserId(userData.user_id);

      // Fetch the module to check authorization
      const response = await fetchWithAuth(`${API_BASE}/api/training-modules/${moduleId}`);

      if (!response.ok) {
        console.error('Module not found or no permission to access');
        alert('Module not found or you do not have permission to access it.');
        router.push('/admin/dashboard/human-in-the-loop');
        return;
      }
      
      const parsedModule = await response.json();
      const moduleData = parsedModule.module || parsedModule.data;

      // Check if user is either the uploader or reviewer
      const isUploader = moduleData.uploaded_by === userData.user_id;
      const isReviewer = moduleData.reviewer_id === userData.user_id;

      if (isUploader && !moduleData.reviewer_id) {
        const { error: assignReviewerError } = await supabase
          .from('training_modules')
          .update({ reviewer_id: userData.user_id })
          .eq('module_id', moduleId);

        if (assignReviewerError) {
          console.error('Failed to auto-assign uploader as reviewer:', assignReviewerError);
        } else {
          moduleData.reviewer_id = userData.user_id;
        }
      }

      // console.log(userData)
      // console.log(moduleData)
      // console.log(isReviewer)
      // console.log(isUploader)
      if (!isUploader && !isReviewer) {
        console.error('User not authorized to access this module');
        alert('You are not authorized to access this module. You must be either the uploader or assigned reviewer.');
        router.push('/admin/dashboard/human-in-the-loop');
        return;
      }

      // User is authorized
      setIsAuthorized(true);
      setAuthChecking(false);
    } catch (error) {
      console.error('Auth check error:', error);
      alert('An error occurred while verifying your access.');
      router.push('/admin/dashboard/human-in-the-loop');
    }
  };

  const getCurrentUser = async () => {
    try {
      if (!user?.email) return;

      const emp = await fetchUserByEmail(user.email);
      if (emp &&  emp.user_id) {
        setCurrentUserId(emp.user_id);
      } else {
        console.warn("Current user not found in database:", user.email);
      }
    } catch (error) {
      console.error('Error fetching current user:', error);
    }
  };

  const fetchModuleAndSubModules = async () => {
    try {
      setLoading(true);

      const resModule = await fetchWithAuth(`${API_BASE}/api/training-modules/${moduleId}`);
      if (!resModule.ok) {
        if (resModule.status === 401 || resModule.status === 403) {
          console.error('Session expired or unauthorized');
          router.push('/login');
          return;
        }
        throw new Error('Module fetch failed');
      }

      const parsedModule = await resModule.json();
      const moduleData = parsedModule.module || parsedModule.data;

      if (moduleData) {
        // Double-check authorization (in case of race conditions)
        const isUploader = moduleData.uploaded_by === currentUserId;
        const isReviewer = moduleData.reviewer_id === currentUserId;

        if (!isUploader && !isReviewer) {
          console.error('Authorization check failed during fetch');
          alert('You are not authorized to access this module.');
          router.push('/admin/dashboard/human-in-the-loop');
          return;
        }

        setModule(moduleData);

        let role: 'uploader' | 'reviewer' | 'both' | null = null;
        if (isUploader && isReviewer) role = 'both';
        else if (isReviewer) role = 'reviewer';
        else if (isUploader) role = 'uploader';
        setUserRole(role);

        const resSub = await fetchWithAuth(`${API_BASE}/api/processed-modules/original-module/${moduleId}`);
        if (!resSub.ok) {
          if (resSub.status === 401 || resSub.status === 403) {
            router.push('/login');
            return;
          }
          throw new Error('Submodules fetch failed');
        }

        const subModulesDataRaw = await resSub.json();
        const subModulesData = subModulesDataRaw.data || [];

        // Sorting by order_index just to be safe
        const subModulesSorted = [...subModulesData].sort((a, b) => (a.order_index ?? 0) - (b.order_index ?? 0));

        if (subModulesSorted && subModulesSorted.length > 0) {
          setSubModules(subModulesSorted);
          setSelectedSubModule(subModulesSorted[0]);
          setEditedContent(subModulesSorted[0].content || '');
          setActiveView('edit');
        }

        // Fetch pending/in_review history for all sub-modules of this module
        await fetchPendingHistory();
      }
    } catch (error) {
      console.error('Error fetching module:', error);
      alert('Failed to load module data.');
    } finally {
      setLoading(false);
    }
  };

  const fetchPendingHistory = async () => {
    try {
      if (!currentUserId) return;

      // Get the latest in_review entry per processed_module_id for this module
      const response = await fetchWithAuth(
        `${API_BASE}/api/content-generation-history/by-original-module/${moduleId}?status=in_review&limit=500`,
        {
          headers: {
            'X-User-ID': currentUserId
          }
        }
      );

      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to fetch pending history');
      }


      // console.log("Inside the pending history")
      const data = await response.json();
      const historyData = data.data.history || [];

      if (historyData && historyData.length > 0) {
        // Build a map: processed_module_id -> latest in_review history entry
        const map: Record<string, ContentHistory> = {};
        for (const entry of historyData) {
          // Only keep the latest one per processed_module_id
          if (!map[entry.processed_module_id]) {
            map[entry.processed_module_id] = entry;
          }
        }
        setPendingHistoryMap(map);
        setHasPendingReview(true);
      } else {
        setPendingHistoryMap({});
        setHasPendingReview(false);
      }
    } catch (error) {
      console.error('Error fetching pending history:', error);
    }
  };

  const handleContentEditableChange = () => {
    const latestContent = contentEditableRef.current?.innerHTML ?? '';
    if (latestContent !== editedContent) {
      setEditedContent(latestContent);
    }
    if (!hasUnsavedChanges) {
      setHasUnsavedChanges(true);
    }
  };

  const saveCurrentSelection = () => {
    const selection = window.getSelection();
    if (selection && selection.rangeCount > 0) {
      savedSelectionRef.current = selection.getRangeAt(0).cloneRange();
    }
  };

  const handleToolbarMouseDown = (event: React.MouseEvent<HTMLButtonElement>) => {
    // Keep editor focus/selection intact while clicking toolbar actions.
    event.preventDefault();
    saveCurrentSelection();
  };

  const syncEditorDomToState = () => {
    if (!contentEditableRef.current) return;
    const nextContent = contentEditableRef.current.innerHTML;
    const activeProcessedModuleId = selectedSubModule?.processed_module_id;

    setEditedContent(nextContent);
    setSelectedSubModule((previous) => previous ? { ...previous, content: nextContent } : previous);
    if (activeProcessedModuleId) {
      setSubModules((previous) => previous.map((subModule) => (
        subModule.processed_module_id === activeProcessedModuleId
          ? { ...subModule, content: nextContent }
          : subModule
      )));
    }
    handleContentEditableChange();
  };

  const createTransientId = () =>
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;

  const placeUploadInsertMarker = () => {
    if (!contentEditableRef.current) return null;
    const editor = contentEditableRef.current;
    const markerId = createTransientId();
    const marker = document.createElement('span');
    marker.setAttribute('data-upload-marker-id', markerId);
    marker.style.display = 'inline-block';
    marker.style.width = '0';
    marker.style.overflow = 'hidden';
    marker.textContent = '\u200b';

    // Try to get a valid range inside the editor
    let insertionRange: Range | null = null;

    // First, try the saved selection
    if (savedSelectionRef.current && editor.contains(savedSelectionRef.current.commonAncestorContainer)) {
      insertionRange = savedSelectionRef.current.cloneRange();
    } else {
      // If no valid saved selection, try the current selection
      const selection = window.getSelection();
      if (selection && selection.rangeCount > 0) {
        const currentRange = selection.getRangeAt(0);
        if (editor.contains(currentRange.commonAncestorContainer)) {
          insertionRange = currentRange.cloneRange();
        }
      }
    }

    // If we have a valid range, insert the marker at that position
    if (insertionRange) {
      insertionRange.deleteContents();
      insertionRange.insertNode(marker);

      const selection = window.getSelection();
      const afterRange = document.createRange();
      afterRange.setStartAfter(marker);
      afterRange.collapse(true);
      selection?.removeAllRanges();
      selection?.addRange(afterRange);
      savedSelectionRef.current = afterRange.cloneRange();
    } else {
      // Fallback: if no valid cursor position, place marker at the end
      editor.appendChild(marker);
    }

    uploadInsertMarkerIdRef.current = markerId;
    return markerId;
  };

  const clearUploadInsertMarker = () => {
    const markerId = uploadInsertMarkerIdRef.current;
    const editor = contentEditableRef.current;
    if (markerId && editor) {
      const marker = editor.querySelector(`span[data-upload-marker-id="${markerId}"]`);
      marker?.remove();
    }
    uploadInsertMarkerIdRef.current = null;
  };

  const insertMarkupAtUploadMarker = (markup: string) => {
    const markerId = uploadInsertMarkerIdRef.current;
    const editor = contentEditableRef.current;
    if (!markerId || !editor || !markup) return false;

    const marker = editor.querySelector(`span[data-upload-marker-id="${markerId}"]`) as HTMLElement | null;
    uploadInsertMarkerIdRef.current = null;
    if (!marker) return false;

    const range = document.createRange();
    range.setStartBefore(marker);
    range.setEndBefore(marker);
    const fragment = range.createContextualFragment(markup);
    const lastNode = fragment.lastChild;
    marker.replaceWith(fragment);

    if (lastNode) {
      const selection = window.getSelection();
      const afterRange = document.createRange();
      afterRange.setStartAfter(lastNode);
      afterRange.collapse(true);
      selection?.removeAllRanges();
      selection?.addRange(afterRange);
      savedSelectionRef.current = afterRange.cloneRange();
    }

    syncEditorDomToState();
    return true;
  };

  const insertMarkupAtCursor = (markup: string) => {
    if (!contentEditableRef.current || !markup) return;
    const editor = contentEditableRef.current;
    editor.focus();

    const hasSavedRangeInsideEditor =
      !!savedSelectionRef.current &&
      editor.contains(savedSelectionRef.current.commonAncestorContainer);

    if (hasSavedRangeInsideEditor) {
      const range = savedSelectionRef.current!.cloneRange();
      range.deleteContents();
      const fragment = range.createContextualFragment(markup);
      const lastNode = fragment.lastChild;
      range.insertNode(fragment);

      if (lastNode) {
        const selection = window.getSelection();
        const afterRange = document.createRange();
        afterRange.setStartAfter(lastNode);
        afterRange.collapse(true);
        selection?.removeAllRanges();
        selection?.addRange(afterRange);
        savedSelectionRef.current = afterRange.cloneRange();
      }
    } else {
      editor.insertAdjacentHTML('beforeend', markup);
    }

    syncEditorDomToState();
    saveCurrentSelection();
  };

  const handleSubModuleClick = (subModule: ProcessedModule) => {
    if (hasUnsavedChanges) {
      if (!confirm('You have unsaved changes. Do you want to discard them?')) {
        return;
      }
    }
    setSelectedSubModule(subModule);
    setHasUnsavedChanges(false);
    setActiveView('edit');
  };

  const insertMediaEmbedAtCursor = (type: ModuleMediaType) => {
    if (!contentEditableRef.current) return;

    const mediaUrl = window.prompt(`Enter a public ${type} URL (YouTube, Google Drive, or direct https://...):`);
    if (!mediaUrl) return;

    if (!/^https?:\/\//i.test(mediaUrl.trim())) {
      alert('Please enter a valid http/https URL.');
      return;
    }

    const title = window.prompt('Optional title for this media:', `${type.toUpperCase()} embed`) || '';
    const description = window.prompt('Optional short description:') || '';

    const embedMarkup = buildMediaEmbedMarkup({
      type,
      src: mediaUrl.trim(),
      title,
      description,
    });

    if (!embedMarkup) {
      alert('Could not create media embed from the provided URL.');
      return;
    }

    insertMarkupAtCursor(embedMarkup);
  };

  const getMediaTypeLabel = (type: ModuleMediaType) => {
    if (type === 'image') return 'image';
    if (type === 'audio') return 'audio';
    return 'video';
  };

  const setMediaUploadingState = (type: ModuleMediaType, isUploading: boolean) => {
    if (type === 'image') {
      setIsUploadingImage(isUploading);
      return;
    }
    if (type === 'audio') {
      setIsUploadingAudio(isUploading);
      return;
    }
    setIsUploadingVideo(isUploading);
  };

  const updateInsertedMediaMetadata = (mediaId: string, title: string, description: string) => {
    if (!contentEditableRef.current) return;

    const editor = contentEditableRef.current;
    const targetFigure = editor.querySelector(`figure.module-media-embed[data-media-id="${mediaId}"]`) as HTMLElement | null;
    if (!targetFigure) return;

    targetFigure.setAttribute('data-media-title', title);
    targetFigure.setAttribute('data-media-description', description);

    const titleEl = targetFigure.querySelector('.module-media-title');
    if (titleEl) titleEl.textContent = title;

    const captionEl = targetFigure.querySelector('.module-media-caption');
    if (captionEl) captionEl.textContent = title;

    let descriptionEl = targetFigure.querySelector('.module-media-description') as HTMLElement | null;
    if (description) {
      if (!descriptionEl) {
        const placeholder = targetFigure.querySelector('.module-media-placeholder');
        if (placeholder) {
          descriptionEl = document.createElement('span');
          descriptionEl.className = 'module-media-description';
          descriptionEl.style.display = 'block';
          descriptionEl.style.color = '#475569';
          descriptionEl.style.fontSize = '12px';
          descriptionEl.style.marginTop = '4px';
          placeholder.appendChild(descriptionEl);
        }
      }
      if (descriptionEl) descriptionEl.textContent = description;
    } else if (descriptionEl) {
      descriptionEl.remove();
    }

    syncEditorDomToState();
  };

  const compressImageFile = async (sourceFile: File): Promise<File> => {
    if (
      typeof window === 'undefined' ||
      sourceFile.type === 'image/gif' ||
      sourceFile.type === 'image/svg+xml'
    ) {
      return sourceFile;
    }

    return new Promise((resolve) => {
      const objectUrl = URL.createObjectURL(sourceFile);
      const img = new Image();
      img.onload = () => {
        try {
          const maxDim = 1200;
          let { width, height } = img;
          if (width > maxDim || height > maxDim) {
            if (width >= height) {
              height = Math.round((height * maxDim) / width);
              width = maxDim;
            } else {
              width = Math.round((width * maxDim) / height);
              height = maxDim;
            }
          }

          const canvas = document.createElement('canvas');
          canvas.width = width;
          canvas.height = height;
          const ctx = canvas.getContext('2d');
          if (!ctx) {
            URL.revokeObjectURL(objectUrl);
            resolve(sourceFile);
            return;
          }

          ctx.drawImage(img, 0, 0, width, height);
          canvas.toBlob(
            (blob) => {
              URL.revokeObjectURL(objectUrl);
              if (blob && blob.size < sourceFile.size) {
                const compressedName = sourceFile.name.replace(/\.[^.]+$/, '') + '.webp';
                resolve(new File([blob], compressedName, { type: 'image/webp' }));
              } else {
                resolve(sourceFile);
              }
            },
            'image/webp',
            0.82
          );
        } catch {
          URL.revokeObjectURL(objectUrl);
          resolve(sourceFile);
        }
      };
      img.onerror = () => {
        URL.revokeObjectURL(objectUrl);
        resolve(sourceFile);
      };
      img.src = objectUrl;
    });
  };

  const handleMediaUpload = async (mediaType: ModuleMediaType, event: React.ChangeEvent<HTMLInputElement>) => {
    const rawFile = event.target.files?.[0];
    event.target.value = '';
    const mediaLabel = getMediaTypeLabel(mediaType);

    const extensionMatchers: Record<ModuleMediaType, RegExp> = {
      video: /\.(mp4|mov|webm|m4v|avi)$/i,
      image: /\.(png|jpe?g|gif|webp|bmp|svg)$/i,
      audio: /\.(mp3|wav|m4a|aac|ogg|flac)$/i,
    };

    const mimePrefix: Record<ModuleMediaType, string> = {
      video: 'video/',
      image: 'image/',
      audio: 'audio/',
    };

    const maxUploadMbByType: Record<ModuleMediaType, number> = {
      video: MAX_VIDEO_UPLOAD_MB,
      image: MAX_IMAGE_UPLOAD_MB,
      audio: MAX_AUDIO_UPLOAD_MB,
    };

    if (!rawFile) {
      clearUploadInsertMarker();
      return;
    }

    if (!rawFile.type.startsWith(mimePrefix[mediaType]) && !extensionMatchers[mediaType].test(rawFile.name)) {
      clearUploadInsertMarker();
      alert(`Please choose a valid ${mediaLabel} file.`);
      return;
    }

    let file = rawFile;
    if (mediaType === 'image') {
      setMediaUploadingState('image', true);
      file = await compressImageFile(rawFile);
    }

    const maxUploadMb = maxUploadMbByType[mediaType];
    if (Number.isFinite(maxUploadMb) && file.size > maxUploadMb * 1024 * 1024) {
      if (mediaType === 'image') setMediaUploadingState('image', false);
      clearUploadInsertMarker();
      alert(
        `Selected file is ${formatFileSize(file.size)}. Max allowed upload size is ${maxUploadMb} MB.`
      );
      return;
    }

    setMediaUploadingState(mediaType, true);
    try {
      const signedUploadResponse = await fetch('/api/module-media/upload', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          action: 'createSignedUploadUrl',
          moduleId,
          mediaType,
          fileName: file.name,
        }),
      });

      if (!signedUploadResponse.ok) {
        const error = await signedUploadResponse.json().catch(() => ({}));
        const message = error.error || error.detail || `${mediaLabel} upload failed`;
        if (signedUploadResponse.status === 413 || error.code === 'FILE_TOO_LARGE') {
          throw new Error(`${message} Please upload a smaller/compressed ${mediaLabel} file.`);
        }
        throw new Error(message);
      }

      const signedPayload = await signedUploadResponse.json();
      const bucket = signedPayload?.bucket as string | undefined;
      const storagePath = signedPayload?.path as string | undefined;
      const uploadToken = signedPayload?.token as string | undefined;

      if (!bucket || !storagePath || !uploadToken) {
        throw new Error(`${mediaLabel} upload failed: missing signed upload details.`);
      }

      const { error: directUploadError } = await supabase.storage
        .from(bucket)
        .uploadToSignedUrl(storagePath, uploadToken, file);

      if (directUploadError) {
        throw new Error(directUploadError.message || `${mediaLabel} upload failed`);
      }

      const { data: publicData } = supabase.storage.from(bucket).getPublicUrl(storagePath);
      const mediaUrl = publicData?.publicUrl;

      if (!mediaUrl) {
        throw new Error(`${mediaLabel} upload succeeded, but no public URL was returned.`);
      }

      const mediaId =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
      const defaultTitle = file.name.replace(/\.[^.]+$/, '') || `${mediaLabel} embed`;

      const embedMarkup = buildMediaEmbedMarkup({
        type: mediaType,
        src: mediaUrl,
        title: defaultTitle,
        description: '',
        embedId: mediaId,
      });

      if (!embedMarkup) {
        throw new Error(`Could not build the ${mediaLabel} embed markup.`);
      }

      const insertedAtMarker = insertMarkupAtUploadMarker(embedMarkup);
      if (!insertedAtMarker) {
        insertMarkupAtCursor(embedMarkup);
      }

      const title = (window.prompt(`Optional title for this ${mediaLabel}:`, defaultTitle) || defaultTitle).trim() || defaultTitle;
      const description = (window.prompt(`Optional short description for this ${mediaLabel}:`) || '').trim();
      updateInsertedMediaMetadata(mediaId, title, description);
    } catch (error) {
      clearUploadInsertMarker();
      console.error(`${mediaLabel} upload error:`, error);
      alert(error instanceof Error ? error.message : `Failed to upload ${mediaLabel}`);
    } finally {
      setMediaUploadingState(mediaType, false);
    }
  };

  const replaceInHtmlTextNodes = (
    html: string,
    search: string,
    replacement: string,
    isCaseSensitive: boolean
  ): { html: string; count: number } => {
    if (!search || typeof window === 'undefined') return { html, count: 0 };
    const escaped = search.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const regex = new RegExp(escaped, isCaseSensitive ? 'g' : 'gi');
    const container = document.createElement('div');
    container.innerHTML = html;

    let count = 0;
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    const textNodes: Text[] = [];
    let currentNode = walker.nextNode();
    while (currentNode) {
      textNodes.push(currentNode as Text);
      currentNode = walker.nextNode();
    }

    for (const node of textNodes) {
      const text = node.nodeValue || '';
      const matches = text.match(regex);
      if (matches && matches.length > 0) {
        count += matches.length;
        node.nodeValue = text.replace(regex, replacement);
      }
    }

    return { html: container.innerHTML, count };
  };

  const replaceInPlainText = (
    text: string,
    search: string,
    replacement: string,
    isCaseSensitive: boolean
  ): { text: string; count: number } => {
    if (!search || !text) return { text, count: 0 };
    const escaped = search.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const regex = new RegExp(escaped, isCaseSensitive ? 'g' : 'gi');
    const matches = text.match(regex);
    if (!matches || matches.length === 0) return { text, count: 0 };
    return { text: text.replace(regex, replacement), count: matches.length };
  };

  const handleReplaceInCurrent = async () => {
    if (!findText || !selectedSubModule) return;
    if (language !== 'en') {
      setFindReplaceStatus('Switch to English (original) to edit content.');
      return;
    }
    const currentHtml = contentEditableRef.current?.innerHTML ?? editedContent;
    const { html: updatedHtml, count: contentCount } = replaceInHtmlTextNodes(
      currentHtml,
      findText,
      replaceText,
      findCaseSensitive
    );
    const currentTitle = selectedSubModule.title || '';
    const { text: updatedTitle, count: titleCount } = replaceInPlainText(
      currentTitle,
      findText,
      replaceText,
      findCaseSensitive
    );
    const totalCount = contentCount + titleCount;
    if (totalCount === 0) {
      setFindReplaceStatus(`No matches found for "${findText}" in this module.`);
      return;
    }

    setFindReplaceBusy(true);
    try {
      const payload: Record<string, string> = {};
      if (contentCount > 0) payload.content = updatedHtml;
      if (titleCount > 0) payload.title = updatedTitle;

      const res = await fetchWithAuth(`${API_BASE}/api/processed-modules/${selectedSubModule.processed_module_id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'Failed to save module');
      }

      const nextSub: ProcessedModule = {
        ...selectedSubModule,
        ...(contentCount > 0 ? { content: updatedHtml } : {}),
        ...(titleCount > 0 ? { title: updatedTitle } : {}),
      };
      if (contentCount > 0) {
        if (contentEditableRef.current) {
          contentEditableRef.current.innerHTML = updatedHtml;
        }
        setEditedContent(updatedHtml);
        setHasUnsavedChanges(false);
      }
      setSelectedSubModule(nextSub);
      setSubModules((prev) =>
        prev.map((m) => (m.processed_module_id === selectedSubModule.processed_module_id ? nextSub : m))
      );
      setFindReplaceStatus(
        `Replaced & saved ${totalCount} occurrence${totalCount === 1 ? '' : 's'} in current module.`
      );
    } catch (err: any) {
      setFindReplaceStatus(err?.message || 'Failed to save changes.Please try again.');
    } finally {
      setFindReplaceBusy(false);
    }
  };

  const handleReplaceInAllSubModules = async () => {
    if (!findText || subModules.length === 0) return;
    setFindReplaceBusy(true);
    setFindReplaceStatus(null);
    try {
      let totalMatches = 0;
      let updatedModulesCount = 0;
      const updatedList: ProcessedModule[] = [];

      for (const sub of subModules) {
        const sourceHtml =
          selectedSubModule?.processed_module_id === sub.processed_module_id && contentEditableRef.current
            ? contentEditableRef.current.innerHTML
            : sub.content || '';
        const { html: updatedHtml, count: contentCount } = replaceInHtmlTextNodes(
          sourceHtml,
          findText,
          replaceText,
          findCaseSensitive
        );
        const { text: updatedTitle, count: titleCount } = replaceInPlainText(
          sub.title || '',
          findText,
          replaceText,
          findCaseSensitive
        );
        const subCount = contentCount + titleCount;
        if (subCount > 0) {
          const payload: Record<string, string> = {};
          if (contentCount > 0) payload.content = updatedHtml;
          if (titleCount > 0) payload.title = updatedTitle;
          const res = await fetchWithAuth(`${API_BASE}/api/processed-modules/${sub.processed_module_id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
          if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            throw new Error(errData.detail || `Failed to update ${sub.title}`);
          }
          totalMatches += subCount;
          updatedModulesCount += 1;
          const nextSub = {
            ...sub,
            ...(contentCount > 0 ? { content: updatedHtml } : {}),
            ...(titleCount > 0 ? { title: updatedTitle } : {}),
          };
          updatedList.push(nextSub);

          if (selectedSubModule?.processed_module_id === sub.processed_module_id) {
            if (contentCount > 0) {
              if (contentEditableRef.current) {
                contentEditableRef.current.innerHTML = updatedHtml;
              }
              setEditedContent(updatedHtml);
              setHasUnsavedChanges(false);
            }
            setSelectedSubModule(nextSub);
          }
        } else {
          updatedList.push(sub);
        }
      }

      setSubModules(updatedList);
      setFindReplaceStatus(
        totalMatches > 0
          ? `Replaced ${totalMatches} occurrence${totalMatches === 1 ? '' : 's'} across ${updatedModulesCount} module${updatedModulesCount === 1 ? '' : 's'} (content & titles) and saved.`
          : `No matches found for "${findText}" in any module.`
      );
    } catch (err: any) {
      setFindReplaceStatus(err?.message || 'Failed to replace across modules.');
    } finally {
      setFindReplaceBusy(false);
    }
  };

  const clearSelectedMediaOutline = (el: HTMLElement | null) => {
    if (el) {
      el.style.outline = '';
      el.style.outlineOffset = '';
    }
  };

  const handleEditorClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (language !== 'en') return;
    const target = e.target as HTMLElement | null;
    const mediaNode = target?.closest('figure.module-media-embed, figure, img') as HTMLElement | null;

    if (selectedMediaElement && selectedMediaElement !== mediaNode) {
      clearSelectedMediaOutline(selectedMediaElement);
    }

    if (mediaNode && contentEditableRef.current?.contains(mediaNode)) {
      mediaNode.style.outline = '2px solid #2563eb';
      mediaNode.style.outlineOffset = '4px';
      const editorRect = contentEditableRef.current.getBoundingClientRect();
      const mediaRect = mediaNode.getBoundingClientRect();
      setSelectedMediaElement(mediaNode);
      setSelectedMediaPos({
        top: Math.max(8, mediaRect.top - editorRect.top + 8),
        left: Math.max(80, mediaRect.right - editorRect.left - 8),
      });
    } else {
      setSelectedMediaElement(null);
      setSelectedMediaPos(null);
    }
  };

  const handleEditSelectedMediaCaption = () => {
    if (!selectedMediaElement || language !== 'en') return;
    const figureEl = selectedMediaElement.closest('figure') as HTMLElement | null;
    const captionEl = figureEl?.querySelector('figcaption') as HTMLElement | null;
    const imgEl = (selectedMediaElement.tagName === 'IMG'
      ? selectedMediaElement
      : selectedMediaElement.querySelector('img')) as HTMLImageElement | null;

    const currentCaption =
      figureEl?.getAttribute('data-media-title') ||
      captionEl?.textContent?.trim() ||
      imgEl?.getAttribute('alt') ||
      '';
    const nextCaption = window.prompt('Edit caption / title:', currentCaption);
    if (nextCaption === null) return;
    const trimmedCaption = nextCaption.trim();

    if (figureEl) {
      if (figureEl.hasAttribute('data-media-title')) {
        figureEl.setAttribute('data-media-title', trimmedCaption);
      }
      let targetCaption = captionEl;
      if (!targetCaption && trimmedCaption) {
        targetCaption = document.createElement('figcaption');
        targetCaption.className = 'module-media-caption';
        targetCaption.style.cssText = 'margin-top:6px;font-size:13px;color:#475569;text-align:center;';
        figureEl.appendChild(targetCaption);
      }
      if (targetCaption) {
        if (trimmedCaption) {
          targetCaption.textContent = trimmedCaption;
        } else {
          targetCaption.remove();
        }
      }
      const titleEl = figureEl.querySelector('.module-media-title');
      if (titleEl && trimmedCaption) titleEl.textContent = trimmedCaption;
    }

    if (imgEl) {
      imgEl.alt = trimmedCaption || 'Content diagram';
    }

    syncEditorDomToState();
  };

  const handleDeleteSelectedMedia = () => {
    if (!selectedMediaElement || language !== 'en') return;
    clearSelectedMediaOutline(selectedMediaElement);
    selectedMediaElement.remove();
    setSelectedMediaElement(null);
    setSelectedMediaPos(null);
    syncEditorDomToState();
  };

  const applyFormat = (command: string, value?: string) => {
    if (language !== 'en' || !contentEditableRef.current) return;
    contentEditableRef.current.focus();
    const selection = window.getSelection();
    if (selection && savedSelectionRef.current && selection.rangeCount === 0) {
      selection.removeAllRanges();
      selection.addRange(savedSelectionRef.current);
    }
    document.execCommand(command, false, value);
    syncEditorDomToState();
  };

  const handleEditorKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (selectedMediaElement && (e.key === 'Backspace' || e.key === 'Delete') && language === 'en') {
      e.preventDefault();
      handleDeleteSelectedMedia();
      return;
    }

    if ((e.ctrlKey || e.metaKey) && language === 'en') {
      const key = e.key.toLowerCase();
      if (key === 'b') {
        e.preventDefault();
        applyFormat('bold');
      } else if (key === 'i') {
        e.preventDefault();
        applyFormat('italic');
      } else if (key === 'u') {
        e.preventDefault();
        applyFormat('underline');
      }
    }
  };

  const parseStudioPreviewTabs = (html: string) => {
    const groups: Array<{ key: string; label: string; items: Array<{ title: string; content: string }> }> = [];
    const ensureGroup = (key: string, label: string) => {
      let g = groups.find((x) => x.key === key);
      if (!g) {
        g = { key, label, items: [] };
        groups.push(g);
      }
      return g;
    };

    const sectionRegex = /<section(?:\s+[^>]*?class=["']([^"']*)["'][^>]*|\s+[^>]*)?>([\s\S]*?)(?:<\/section>|$)/gi;
    let match: RegExpExecArray | null;
    let lastSectionKey = 'overview';
    let foundAny = false;

    while ((match = sectionRegex.exec(html || '')) !== null) {
      const className = (match[1] || '').trim();
      const sectionHTML = (match[2] || '').trim();
      if (!sectionHTML) continue;
      foundAny = true;

      const titleMatch = sectionHTML.match(/<h[2-3][^>]*>([\s\S]*?)<\/h[2-3]>/i);
      const title = titleMatch ? titleMatch[1].replace(/<[^>]*>/g, '').trim() : '';

      if (className.includes('learning-objectives')) {
        ensureGroup('overview', 'Overview').items.push({ title: title || 'Learning Objectives', content: sectionHTML });
      } else if (className.includes('module-section')) {
        const numMatch = title.match(/Section\s+(\d+)/i);
        const key = numMatch ? `section-${numMatch[1]}` : `section-${groups.length}`;
        const label = numMatch ? `Section ${numMatch[1]}` : (title || 'Section');
        ensureGroup(key, label).items.push({ title, content: sectionHTML });
        lastSectionKey = key;
      } else if (className.includes('activity')) {
        ensureGroup(lastSectionKey, lastSectionKey === 'overview' ? 'Overview' : '').items.push({ title: title || 'Activity', content: sectionHTML });
      } else if (className.includes('module-summary')) {
        ensureGroup('conclusion', 'Module Summary').items.push({ title: title || 'Module Summary', content: sectionHTML });
      } else {
        const key = `section-${groups.length}`;
        ensureGroup(key, title || 'Section').items.push({ title, content: sectionHTML });
        lastSectionKey = key;
      }
    }

    if (!foundAny && (html || '').trim()) {
      ensureGroup('overview', 'Overview').items.push({ title: '', content: html });
    }

    return groups.filter((g) => g.items.length > 0);
  };

  const handleVideoUpload = (event: React.ChangeEvent<HTMLInputElement>) => {
    handleMediaUpload('video', event);
  };

  const handleImageUpload = (event: React.ChangeEvent<HTMLInputElement>) => {
    handleMediaUpload('image', event);
  };

  const handleAudioUpload = (event: React.ChangeEvent<HTMLInputElement>) => {
    handleMediaUpload('audio', event);
  };

  const handleMediaUploadButtonClick = (mediaType: ModuleMediaType) => {
    // Ensure editor is focused and capture current cursor position
    const editor = contentEditableRef.current;
    if (!editor) return;
   
    editor.focus();
   
    // Capture the current selection/cursor position
    const selection = window.getSelection();
    if (selection && selection.rangeCount > 0) {
      savedSelectionRef.current = selection.getRangeAt(0).cloneRange();
    }
   
    // Place the marker at the current position
    placeUploadInsertMarker();

    if (mediaType === 'image') {
      imageUploadInputRef.current?.click();
      return;
    }
    if (mediaType === 'audio') {
      audioUploadInputRef.current?.click();
      return;
    }

    // Open file picker
    videoUploadInputRef.current?.click();
  };

  const handleVideoUploadButtonClick = () => {
    handleMediaUploadButtonClick('video');
  };

  const handleImageUploadButtonClick = () => {
    handleMediaUploadButtonClick('image');
  };

  const handleAudioUploadButtonClick = () => {
    handleMediaUploadButtonClick('audio');
  };

  const handleMediaSourceClick = (mediaType: ModuleMediaType, source: 'local' | 'link') => {
    if (source === 'local') {
      handleMediaUploadButtonClick(mediaType);
      setActiveMediaMenu(null);
      return;
    }

    const editor = contentEditableRef.current;
    if (editor) {
      editor.focus();
      saveCurrentSelection();
    }

    insertMediaEmbedAtCursor(mediaType);
    setActiveMediaMenu(null);
  };

  const parseModuleContentForExport = (html: string) => {
    const parser = new DOMParser();
    const parsedDocument = parser.parseFromString(html || '', 'text/html');
    return parsedDocument.body.innerHTML;
  };

  const handleExportAsPdf = async () => {
    if (!module || subModules.length === 0) {
      alert('No module content available to export.');
      return;
    }
    if (isExportingPdf) return;

    const currentlyEditingId = selectedSubModule?.processed_module_id;
    const currentlyEditedHtml = contentEditableRef.current?.innerHTML ?? editedContent;

    const exportSubModules = subModules.map((subModule) => {
      if (activeView === 'edit' && currentlyEditingId && subModule.processed_module_id === currentlyEditingId) {
        return {
          ...subModule,
          content: currentlyEditedHtml || subModule.content,
        };
      }
      return subModule;
    });

    const exportRoot = document.createElement('div');
    exportRoot.style.position = 'fixed';
    exportRoot.style.left = '0';
    exportRoot.style.top = '0';
    exportRoot.style.width = '1024px';
    exportRoot.style.background = '#ffffff';
    exportRoot.style.padding = '32px';
    exportRoot.style.opacity = '0.01';
    exportRoot.style.pointerEvents = 'none';
    exportRoot.style.overflow = 'hidden';
    exportRoot.style.maxHeight = 'none';

    exportRoot.innerHTML = `
      <style>
        .pdf-root { color: #0f172a; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif; }
        .pdf-header { margin-bottom: 24px; border-bottom: 1px solid #cbd5e1; padding-bottom: 12px; }
        .pdf-header h1 { margin: 0; font-size: 30px; line-height: 1.2; color: #1e293b; font-weight: 800; }
        .pdf-header p { margin: 8px 0 0 0; color: #64748b; font-size: 12px; }
        .pdf-module { margin-bottom: 30px; page-break-inside: avoid; }
        .pdf-module-index { display: inline-block; background: #e2e8f0; color: #334155; font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 999px; margin-bottom: 10px; }
        .pdf-module h2 { margin: 0 0 12px 0; font-size: 24px; line-height: 1.25; color: #1e293b; font-weight: 700; }
        .pdf-content h1 { margin: 24px 0 16px 0; font-size: 30px; line-height: 1.2; color: #1e293b; }
        .pdf-content h2 { margin: 20px 0 12px 0; font-size: 24px; line-height: 1.25; color: #1e293b; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; }
        .pdf-content h3 { margin: 16px 0 10px 0; font-size: 20px; line-height: 1.3; color: #1e293b; }
        .pdf-content h4 { margin: 14px 0 8px 0; font-size: 18px; line-height: 1.3; color: #1e293b; }
        .pdf-content p { margin: 0 0 14px 0; color: #334155; line-height: 1.7; }
        .pdf-content ul, .pdf-content ol { margin: 0 0 16px 22px; color: #334155; }
        .pdf-content li { margin-bottom: 6px; }
        .pdf-content strong { color: #0f172a; font-weight: 700; }
        .pdf-content blockquote { margin: 14px 0; border-left: 4px solid #3b82f6; padding: 8px 0 8px 14px; background: #eff6ff; font-style: italic; }
        .pdf-content table { width: 100%; border-collapse: collapse; margin: 20px 0; }
        .pdf-content th { border: 1px solid #cbd5e1; background: #f1f5f9; color: #0f172a; font-weight: 700; text-align: left; padding: 10px 12px; }
        .pdf-content td { border: 1px solid #e2e8f0; color: #334155; padding: 10px 12px; }
        .pdf-content img { max-width: 100%; border-radius: 8px; margin: 18px 0; }
        .callout { padding: 1rem; margin: 1.5rem 0; border-radius: 0.5rem; border-left: 4px solid; }
        .callout.tip { background-color: #f0f9ff; border-color: #3b82f6; }
        .callout.warning { background-color: #fef3c7; border-color: #f59e0b; }
        .callout.definition { background-color: #f3f4f6; border-color: #6b7280; }
        .callout h4 { margin-top: 0; margin-bottom: 0.5rem; font-weight: 600; }
        .key-takeaway { background-color: #ecfdf5; border-left: 4px solid #10b981; padding: 1rem; margin: 1.5rem 0; border-radius: 0.375rem; }
        .key-takeaway strong { color: #047857; }
        .learning-objectives { background-color: #f9fafb; padding: 1.5rem; border-radius: 0.5rem; margin-bottom: 2rem; }
        .learning-objectives h2 { color: #1e293b; margin-top: 0; }
        .learning-objectives ol { margin-bottom: 0; }
        .module-section { margin-bottom: 3rem; }
        .activity { background-color: #fef3c7; padding: 1.5rem; border-radius: 0.5rem; border-left: 4px solid #f59e0b; margin: 2rem 0; }
        .activity h3 { color: #92400e; margin-top: 0; }
        .module-summary { background-color: #dbeafe; padding: 1.5rem; border-radius: 0.5rem; margin-top: 3rem; }
        .module-summary h2 { color: #1e40af; margin-top: 0; }
        table caption { caption-side: top; font-weight: 600; margin-bottom: 0.5rem; color: #1e293b; }
        .diff-added { background-color: #dcfce7; }
        .diff-removed { background-color: #fee2e2; text-decoration: line-through; }
      </style>
      <div class="pdf-root">
        <div class="pdf-header">
          <h1>${module.title || 'Training Module'}</h1>
          <p>Exported on ${new Date().toLocaleString()}</p>
        </div>
        ${exportSubModules
          .map((subModule, index) => {
            const parsedHtml = parseModuleContentForExport(subModule.content || '');
            return `
              <section class="pdf-module">
                <div class="pdf-module-index">Sub-Module ${index + 1}${subModule.section_type ? ` • ${subModule.section_type}` : ''}</div>
                <h2>${subModule.title}</h2>
                <div class="pdf-content">
                  ${parsedHtml || '<p>No content available</p>'}
                </div>
              </section>
            `;
          })
          .join('')}
      </div>
    `;

    document.body.appendChild(exportRoot);

    try {
      setIsExportingPdf(true);

      // Let browser layout/styles/fonts settle before html2canvas snapshots the node.
      if (document.fonts?.ready) {
        await document.fonts.ready;
      }
      await new Promise<void>((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      });

      const pdf = new jsPDF({ orientation: 'portrait', unit: 'pt', format: 'a4' });

      await new Promise<void>((resolve) => {
        (pdf as any).html(exportRoot, {
          margin: [24, 20, 24, 20],
          autoPaging: 'text',
          html2canvas: {
            scale: 0.55,
            useCORS: true,
            backgroundColor: '#ffffff',
            scrollX: 0,
            scrollY: 0,
          },
          callback: () => resolve(),
          x: 0,
          y: 0,
          width: 480,
          windowWidth: exportRoot.scrollWidth,
        });
      });

      const safeTitle = (module.title || 'training-module')
        .trim()
        .replace(/[^a-zA-Z0-9-_ ]/g, '')
        .replace(/\s+/g, '-');
      pdf.save(`${safeTitle || 'training-module'}-export.pdf`);
    } catch (error) {
      console.error('Error exporting module PDF:', error);
      alert('Failed to export PDF. Please try again.');
    } finally {
      setIsExportingPdf(false);
      exportRoot.remove();
    }
  };

  const logToErrorLogs = async (error: any, action: string) => {
    try {
      const errorMsg = error?.message || String(error);
      const stackTrace = error?.stack || null;
      await fetch('/api/logs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email_id: user?.email || null,
          error: errorMsg,
          stack_trace: stackTrace,
          error_type: 'ExpertInTheLoopError',
          action: action,
          page_url: typeof window !== 'undefined' ? window.location.href : null,
        })
      }).catch(() => {});
    } catch (e) {
      console.warn('Failed to dispatch error log:', e);
    }
  };

  // ADMIN: Save edits locally (no DB write yet, just prepare for request approval)
  const handleSaveChanges = () => {
    if (!selectedSubModule || !contentEditableRef.current) return;
    const newContent = contentEditableRef.current.innerHTML;
    setEditedContent(newContent);
    setHasUnsavedChanges(false);
    alert('Changes saved locally. Click "Request Approval" to submit for review.');
  };

  // ADMIN: Request Approval - store new content in content_generation_history with status in_review
  const handleRequestApproval = async () => {
    if (!selectedSubModule || !contentEditableRef.current || !currentUserId) return;

    const newContent = contentEditableRef.current.innerHTML;

    if (!confirm('Submit your changes for reviewer approval?')) return;

    setSubmitting(true);
    try {
      // Insert new history entry with status in_review
      const historyResponse = await fetchWithAuth(`${API_BASE}/api/content-generation-history/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-User-ID': currentUserId
        },
        body: JSON.stringify({
          processed_module_id: selectedSubModule.processed_module_id,
          original_module_id: moduleId,
          content: newContent,
          status: 'in_review'
        })
      });

      if (!historyResponse.ok) {
        const error = await historyResponse.json();
        throw new Error(error.detail || 'Failed to create history entry');
      }

      // Update the training module review_stage to in_review using PATCH /review-stage
      const updateResponse = await fetchWithAuth(`${API_BASE}/api/training-modules/${moduleId}/review-stage`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ review_stage: 'in_review' })
      });
      if (!updateResponse.ok) {
        const errJson = await updateResponse.json().catch(() => ({}));
        throw new Error(errJson.detail || 'Failed to update training module status');
      }

      setHasUnsavedChanges(false);

      alert('Changes submitted for review! The reviewer will be notified.');

      // Refresh data
      await fetchPendingHistory();
      // Refresh module to get updated review_stage
      const resModule = await fetchWithAuth(`${API_BASE}/api/training-modules/${moduleId}`);
      if (resModule.ok) {
        const parsed = await resModule.json();
        setModule(parsed.module || parsed.data);
      }

      // Update local state with the saved content
      const updatedSubModules = subModules.map(sm =>
        sm.processed_module_id === selectedSubModule.processed_module_id
          ? { ...sm, content: newContent }
          : sm);

      setSubModules(updatedSubModules);
    } catch (error) {
      console.error('Error submitting for approval:', error);
      await logToErrorLogs(error, `RequestApproval:module:${moduleId}`);
      alert('Failed to submit for review');
    } finally {
      setSubmitting(false);
    }
  };
     
  // REVIEWER: Save reviewer edits to history (overwrite the in_review entry)
  const handleReviewerSave = async () => {
    if (!selectedSubModule || !contentEditableRef.current || !currentUserId) return;

    const newContent = contentEditableRef.current.innerHTML;
    const existingPending = pendingHistoryMap[selectedSubModule.processed_module_id];

    setSubmitting(true);
    try {
      if (existingPending) {
        // Update existing in_review entry with reviewer's edits
        const response = await fetchWithAuth(
          `${API_BASE}/api/content-generation-history/${existingPending.content_generation_history_id}`,
          {
            method: 'PATCH',
            headers: {
              'Content-Type': 'application/json',
              'X-User-ID': currentUserId
            },
            body: JSON.stringify({ content: newContent })
          }
        );

        if (!response.ok) {
          const error = await response.json();
          throw new Error(error.detail || 'Failed to update history');
        }
      } else {
        // Create new in_review entry with reviewer's edits
        const response = await fetchWithAuth(`${API_BASE}/api/content-generation-history/`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-User-ID': currentUserId
          },
          body: JSON.stringify({
            processed_module_id: selectedSubModule.processed_module_id,
            original_module_id: moduleId,
            content: newContent,
            status: 'in_review'
          })
        });

        if (!response.ok) {
          const error = await response.json();
          throw new Error(error.detail || 'Failed to create history entry');
        }
      }

      setHasUnsavedChanges(false);
      alert('Your edits have been saved.');
      await fetchPendingHistory();
    } catch (error) {
      console.error('Error saving reviewer edits:', error);
      await logToErrorLogs(error, `ReviewerSave:module:${moduleId}`);
      alert('Failed to save edits');
    } finally {
      setSubmitting(false);
    }
  };

  // REVIEWER: Final Approval - push all in_review content to processed_modules (live)
  const handleFinalApproval = async () => {
    if (!confirm('Approve all changes and push to live? This will update the content visible to employees.')) return;

    if (!currentUserId) return;

    setSubmitting(true);
    try {
      // Get all in_review history entries for this module
      const response = await fetchWithAuth(
        `${API_BASE}/api/content-generation-history/by-original-module/${moduleId}?status=in_review&limit=500`,
        {
          headers: {
            'X-User-ID': currentUserId
          }
        }
      );

      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to fetch pending entries');
      }

      const data = await response.json();
      const pendingEntries = data.history || data.data?.history || [];

      if (!pendingEntries || pendingEntries.length === 0) {
        alert('No pending changes to approve.');
        setSubmitting(false);
        return;
      }

      // Get latest entry per processed_module_id
      const latestPerModule: Record<string, ContentHistory> = {};
      for (const entry of pendingEntries) {
        if (!latestPerModule[entry.processed_module_id]) {
          latestPerModule[entry.processed_module_id] = entry;
        }
      }

      // Push each approved content to processed_modules and verify every update
      for (const [processedModuleId, historyEntry] of Object.entries(latestPerModule)) {
        const updatePmResponse = await fetchWithAuth(`${API_BASE}/api/processed-modules/${processedModuleId}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ content: historyEntry.content })
        });

        if (!updatePmResponse.ok) {
          const errData = await updatePmResponse.json().catch(() => ({}));
          const errMsg = errData.detail || `Failed to update submodule ${processedModuleId}`;
          console.error(`Failed to update processed_module ${processedModuleId}:`, errData);
          await logToErrorLogs(new Error(errMsg), `FinalApproval:update_processed_module:${processedModuleId}`);
          throw new Error(errMsg);
        }
      }

      // Mark all in_review entries for this module as approved
      for (const entry of pendingEntries) {
        const statusResponse = await fetchWithAuth(
          `${API_BASE}/api/content-generation-history/${entry.content_generation_history_id}/status`,
          {
            method: 'PATCH',
            headers: {
              'Content-Type': 'application/json',
              'X-User-ID': currentUserId
            },
            body: JSON.stringify({ status: 'approved' })
          }
        );

        if (!statusResponse.ok) {
          console.error(`Failed to update status for ${entry.content_generation_history_id}`);
          await logToErrorLogs(new Error(`Failed to update status for ${entry.content_generation_history_id}`), `FinalApproval:update_history_status:${entry.content_generation_history_id}`);
        }
      }

      // Update training module review_stage to approved via PATCH
      const updateResponse = await fetchWithAuth(`${API_BASE}/api/training-modules/${moduleId}/review-stage`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ review_stage: 'approved' })
      });

      if (!updateResponse.ok) {
        const errJson = await updateResponse.json().catch(() => ({}));
        throw new Error(errJson.detail || 'Failed to update training module status');
      }

      // Update local state immediately with approved content
      const updatedSubModules = subModules.map(sm => {
        const approvedEntry = latestPerModule[sm.processed_module_id];
        return approvedEntry ? { ...sm, content: approvedEntry.content } : sm;
      });
      setSubModules(updatedSubModules);
      if (selectedSubModule && latestPerModule[selectedSubModule.processed_module_id]) {
        const newApproved = latestPerModule[selectedSubModule.processed_module_id].content;
        setSelectedSubModule(prev => prev ? { ...prev, content: newApproved } : prev);
        setEditedContent(newApproved);
      }
      setPendingHistoryMap({});
      setHasPendingReview(false);

      alert('All changes approved and pushed to live!');
      router.push('/admin/dashboard/human-in-the-loop');
    } catch (error) {
      console.error('Error approving changes:', error);
      await logToErrorLogs(error, `FinalApproval:module:${moduleId}`);
      alert(`Failed to approve changes: ${error instanceof Error ? error.message : String(error)}`);
    } finally {
      setSubmitting(false);
    }
  };

  const handleReject = async () => {
    if (!confirm('Reject all pending changes? This will discard the submitted edits.')) return;

    if (!currentUserId) return;

    setSubmitting(true);
    try {
      // Get all in_review entries first
      const response = await fetchWithAuth(
        `${API_BASE}/api/content-generation-history/by-original-module/${moduleId}?status=in_review&limit=500`,
        {
          headers: {
            'X-User-ID': currentUserId
          }
        }
      );

      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to fetch pending entries');
      }

      const data = await response.json();
      const pendingEntries = data.history || data.data?.history || [];

      // Mark all in_review entries as rejected
      for (const entry of pendingEntries) {
        const statusResponse = await fetchWithAuth(
          `${API_BASE}/api/content-generation-history/${entry.content_generation_history_id}/status`,
          {
            method: 'PATCH',
            headers: {
              'Content-Type': 'application/json',
              'X-User-ID': currentUserId
            },
            body: JSON.stringify({ status: 'rejected' })
          }
        );

        if (!statusResponse.ok) {
          console.error(`Failed to reject ${entry.content_generation_history_id}`);
          await logToErrorLogs(new Error(`Failed to reject ${entry.content_generation_history_id}`), `Reject:update_history_status:${entry.content_generation_history_id}`);
        }
      }

      // Update training module review_stage to rejected via PATCH
      const updateResponse = await fetchWithAuth(`${API_BASE}/api/training-modules/${moduleId}/review-stage`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ review_stage: 'rejected' })
      });

      if (!updateResponse.ok) {
        const errJson = await updateResponse.json().catch(() => ({}));
        throw new Error(errJson.detail || 'Failed to update training module status');
      }

      setPendingHistoryMap({});
      setHasPendingReview(false);

      alert('Changes rejected.');
      router.push('/admin/dashboard/human-in-the-loop');
    } catch (error) {
      console.error('Error rejecting:', error);
      await logToErrorLogs(error, `Reject:module:${moduleId}`);
      alert('Failed to reject');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRequestChanges = async () => {
    try {
      const updateResponse = await fetchWithAuth(`${API_BASE}/api/training-modules/${moduleId}/review-stage`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ review_stage: 'in_review' })
      });
      if (!updateResponse.ok) {
        const errJson = await updateResponse.json().catch(() => ({}));
        throw new Error(errJson.detail || 'Failed to update module status');
      }
      alert('Module moved to In Review status');
    } catch (error) {
      console.error('Error updating module:', error);
      await logToErrorLogs(error, `RequestChanges:module:${moduleId}`);
      alert('Failed to update module status');
    }
  };

  const getReviewStageColor = (stage?: string) => {
    switch (stage) {
      case 'approved': return 'bg-green-50 text-green-600';
      case 'in_review': return 'bg-blue-50 text-blue-600';
      case 'rejected': return 'bg-red-50 text-red-600';
      case 'pending': return 'bg-gray-100 text-gray-700';
      default: return 'bg-gray-100 text-gray-700';
    }
  };

  const getReviewStageLabel = (stage?: string) => {
    switch (stage) {
      case 'approved': return 'Approved';
      case 'in_review': return 'In Review';
      case 'rejected': return 'Rejected';
      case 'pending': return 'Awaiting Review';
      default: return 'Unknown';
    }
  };

  const getRoleBadge = () => {
    switch (userRole) {
      case 'uploader':
        return (
          <span className="inline-flex items-center px-3 py-1.5 rounded-full text-xs font-semibold bg-purple-50 text-purple-700 border border-purple-200">
            <Upload size={14} className="mr-1.5" />
            You are the Uploader
          </span>
        );
      case 'reviewer':
        return (
          <span className="inline-flex items-center px-3 py-1.5 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 border border-blue-200">
            <UserCheck size={14} className="mr-1.5" />
            You are the Reviewer
          </span>
        );
      case 'both':
        return (
          <div className="flex gap-2">
            <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-purple-50 text-purple-700 border border-purple-200">
              <Upload size={12} className="mr-1" />
              Uploader
            </span>
            <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 border border-blue-200">
              <UserCheck size={12} className="mr-1" />
              Reviewer
            </span>
          </div>
        );
      default:
        return null;
    }
  };

  // Apply consistent table styling to arbitrary HTML content (client-side only)
  const styleHtmlTables = (content: string) => {
    if (typeof window === 'undefined') return content;
    try {
      const container = document.createElement('div');
      container.innerHTML = content || '';

      const tables = container.querySelectorAll('table');
      tables.forEach((table) => {
        table.className = 'w-full border-2 border-gray-300 rounded-lg overflow-hidden shadow-sm mb-6';
        table.setAttribute('style', 'border-collapse: collapse; border: 2px solid rgb(0, 0, 0); table-layout: fixed; word-wrap: break-word;');

        // Style table headers
        const headers = table.querySelectorAll('thead th, thead td');
        headers.forEach((header) => {
          header.className = 'bg-blue-50 border border-gray-300 px-4 py-3 text-left font-semibold text-gray-900 text-sm';
          (header as HTMLElement).style.cssText = 'border: 1px solid rgb(0, 0, 0); padding: 12px 16px; background-color: #eff6ff; font-weight: 600;';
        });

        // Style table rows
        const rows = table.querySelectorAll('tr');
        rows.forEach((row) => {
          (row as HTMLElement).style.cssText = 'border-bottom: 2px solid rgb(21, 22, 22);';
        });

        // Style table body
        const bodyRows = table.querySelectorAll('tbody tr');
        const cells = table.querySelectorAll('tbody td, tbody th');
        cells.forEach((cell, idx) => {
          const cols = (bodyRows[0]?.children.length) || 1;
          const isEvenRow = Math.floor(idx / cols) % 2;
          cell.className = `border border-gray-300 px-4 py-3 text-gray-800 text-sm ${isEvenRow ? 'bg-white' : 'bg-gray-50'}`;
          (cell as HTMLElement).style.cssText = `border: 1px solid rgb(11, 12, 12); padding: 12px 16px; ${isEvenRow ? 'background-color: #ffffff;' : 'background-color: #f9fafb;'}`;
        });
      });

      return container.innerHTML;
    } catch (error) {
      console.error('Error styling tables:', error);
      return content;
    }
  };

  const ContentRenderer = ({ htmlContent }: { htmlContent: string }) => {
    const styledHtml = styleHtmlTables(htmlContent || '');

    return (
      <MediaAwareHtml
        html={styledHtml}
        className="prose prose-sm max-w-none
          prose-headings:font-bold prose-headings:text-[#1E293B]
          prose-h1:text-3xl prose-h1:mb-6 prose-h1:mt-8
          prose-h2:text-2xl prose-h2:mb-4 prose-h2:mt-6 prose-h2:pb-2 prose-h2:border-b prose-h2:border-slate-200
          prose-h3:text-xl prose-h3:mb-3 prose-h3:mt-4
          prose-h4:text-lg prose-h4:mb-2 prose-h4:mt-3
          prose-p:text-slate-700 prose-p:leading-relaxed prose-p:mb-4
          prose-strong:text-slate-900 prose-strong:font-semibold
          prose-ul:list-disc prose-ul:ml-6 prose-ul:mb-4
          prose-ol:list-decimal prose-ol:ml-6 prose-ol:mb-4
          prose-li:text-slate-700 prose-li:mb-2
          prose-blockquote:border-l-4 prose-blockquote:border-blue-500 prose-blockquote:pl-4 prose-blockquote:italic prose-blockquote:bg-blue-50 prose-blockquote:py-2 prose-blockquote:my-4
          prose-table:w-full prose-table:border-collapse prose-table:my-6
          prose-thead:bg-slate-100
          prose-th:border prose-th:border-slate-300 prose-th:px-4 prose-th:py-3 prose-th:text-left prose-th:font-semibold prose-th:text-slate-900
          prose-td:border prose-td:border-slate-200 prose-td:px-4 prose-td:py-3 prose-td:text-slate-700
          prose-img:rounded-lg prose-img:shadow-md prose-img:my-6"
      />
    );
  };

  // Custom styles for callout boxes etc.
  useEffect(() => {
    const style = document.createElement('style');
    style.textContent = `
      .callout { padding: 1rem; margin: 1.5rem 0; border-radius: 0.5rem; border-left: 4px solid; }
      .callout.tip { background-color: #f0f9ff; border-color: #3b82f6; }
      .callout.warning { background-color: #fef3c7; border-color: #f59e0b; }
      .callout.definition { background-color: #f3f4f6; border-color: #6b7280; }
      .callout h4 { margin-top: 0; margin-bottom: 0.5rem; font-weight: 600; }
      .key-takeaway { background-color: #ecfdf5; border-left: 4px solid #10b981; padding: 1rem; margin: 1.5rem 0; border-radius: 0.375rem; }
      .key-takeaway strong { color: #047857; }
      .learning-objectives { background-color: #f9fafb; padding: 1.5rem; border-radius: 0.5rem; margin-bottom: 2rem; }
      .learning-objectives h2 { color: #1e293b; margin-top: 0; }
      .learning-objectives ol { margin-bottom: 0; }
      .module-section { margin-bottom: 3rem; }
      .activity { background-color: #fef3c7; padding: 1.5rem; border-radius: 0.5rem; border-left: 4px solid #f59e0b; margin: 2rem 0; }
      .activity h3 { color: #92400e; margin-top: 0; }
      .module-summary { background-color: #dbeafe; padding: 1.5rem; border-radius: 0.5rem; margin-top: 3rem; }
      .module-summary h2 { color: #1e40af; margin-top: 0; }
      table caption { caption-side: top; font-weight: 600; margin-bottom: 0.5rem; color: #1e293b; }
      .diff-added { background-color: #dcfce7; }
      .diff-removed { background-color: #fee2e2; text-decoration: line-through; }
    `;
    document.head.appendChild(style);
    return () => { document.head.removeChild(style); };
  }, []);

  const isReviewer = userRole === 'reviewer' || userRole === 'both';
  const isUploader = userRole === 'uploader';

  // Get the pending content for the currently selected sub-module
  const currentPending = selectedSubModule ? pendingHistoryMap[selectedSubModule.processed_module_id] : null;

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="w-10 h-10 border-4 border-[#3B66F5]/20 border-t-[#3B66F5] rounded-full animate-spin"></div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#FAFBFC]">
      {/* Header */}
      <header className="bg-white border-b border-slate-200 sticky top-0 z-50">
        <div className="px-4 sm:px-8 py-4">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
            <div className="flex items-center gap-4">
              <button
                onClick={() => router.push('/admin/dashboard/human-in-the-loop')}
                className="p-2 hover:bg-slate-100 rounded-lg transition-colors"
              >
                <ArrowLeft size={20} />
              </button>
              <div>
                <h1 className="text-xl font-bold text-[#1E293B] line-clamp-1">{module?.title || 'Module Review'}</h1>
                <div className="flex items-center gap-2 sm:gap-4 mt-1 text-sm text-slate-500">
                  <span>Sub-Modules: <span className="font-medium">{subModules.length}</span></span>
                  <span className="hidden sm:inline">•</span>
                  <span className="text-xs sm:text-sm">ID: <span className="font-medium">{moduleId.slice(0, 8)}</span></span>
                </div>
              </div>
            </div>

            <div className="flex items-center justify-end gap-3">
              {getRoleBadge()}
              <span className={`inline-flex items-center px-3 py-1.5 rounded-full text-xs font-semibold ${getReviewStageColor(module?.review_stage)}`}>
                {getReviewStageLabel(module?.review_stage)}
              </span>
            </div>
          </div>

          {/* Role-specific banners */}
          <div className="mt-4 space-y-3">
            {isUploader && !hasPendingReview && (
              <div className="bg-purple-50 border border-purple-200 text-purple-800 px-4 py-3 rounded-lg flex items-start sm:items-center gap-3">
                <Upload size={18} className="flex-shrink-0 mt-0.5 sm:mt-0" />
                <span className="font-medium text-sm">You uploaded this module. Edit content and click "Request Approval" to submit changes for review.</span>
              </div>
            )}

            {isUploader && hasPendingReview && (
              <div className="bg-amber-50 border border-amber-200 text-amber-800 px-4 py-3 rounded-lg flex items-start sm:items-center gap-3">
                <Clock size={18} className="flex-shrink-0 mt-0.5 sm:mt-0" />
                <span className="font-medium text-sm">Your changes are pending review. The reviewer has been notified. You can view the submitted changes in the "Compare Changes" tab.</span>
              </div>
            )}

            {isReviewer && userRole === 'reviewer' && hasPendingReview && (
              <div className="bg-blue-50 border border-blue-200 text-blue-800 px-4 py-3 rounded-lg flex items-start sm:items-center gap-3">
                <AlertTriangle size={18} className="flex-shrink-0 mt-0.5 sm:mt-0" />
                <span className="font-medium text-sm">⚡ Review requested! The admin has submitted changes for your approval. Review the changes in "Compare Changes" tab, make edits if needed, then approve or reject.</span>
              </div>
            )}

            {isReviewer && userRole === 'reviewer' && !hasPendingReview && (
              <div className="bg-blue-50 border border-blue-200 text-blue-800 px-4 py-3 rounded-lg flex items-start sm:items-center gap-3">
                <UserCheck size={18} className="flex-shrink-0 mt-0.5 sm:mt-0" />
                <span className="font-medium text-sm">You are assigned to review this module. No pending changes to review at this time.</span>
              </div>
            )}

            {userRole === 'both' && hasPendingReview && (
              <div className="bg-indigo-50 border border-indigo-200 text-indigo-800 px-4 py-3 rounded-lg flex items-start sm:items-center gap-3">
                <AlertTriangle size={18} className="flex-shrink-0 mt-0.5 sm:mt-0" />
                <span className="font-medium text-sm">Changes are pending review. You have full authority to edit and approve.</span>
              </div>
            )}

            {userRole === 'both' && !hasPendingReview && (
              <div className="bg-indigo-50 border border-indigo-200 text-indigo-800 px-4 py-3 rounded-lg flex items-start sm:items-center gap-3">
                <Sparkles size={18} className="flex-shrink-0 mt-0.5 sm:mt-0" />
                <span className="font-medium text-sm">You uploaded and are reviewing this module. Edit content and submit or approve directly.</span>
              </div>
            )}
          </div>
        </div>
      </header>

      {/* Main Content */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 p-4 sm:p-8 pb-28">
        {/* Left Panel - Sub-Modules List */}
        <div className="lg:col-span-3 flex flex-col">
          <Card className="flex-1 bg-white border-slate-200 overflow-hidden flex flex-col">
            <div className="p-4 border-b border-slate-200">
              <div className="flex items-center gap-2 mb-2">
                <div className="w-5 h-5 bg-blue-100 rounded flex items-center justify-center">
                  <FileText size={14} className="text-blue-600" />
                </div>
                <h3 className="font-semibold text-[#1E293B]">Sub-Modules</h3>
              </div>
              <p className="text-xs text-slate-500">Total: {subModules.length} modules</p>
            </div>

            <div className="flex-1 overflow-y-auto p-2 sm:p-4 space-y-2 max-h-64 lg:max-h-none">
              {subModules.length === 0 ? (
                <div className="text-center py-8 text-slate-400">
                  <FileText size={32} className="mx-auto mb-2 opacity-50" />
                  <p className="text-sm">No sub-modules found</p>
                </div>
              ) : (
                subModules.map((subModule, index) => {
                  const hasPending = !!pendingHistoryMap[subModule.processed_module_id];
                  return (
                    <div
                      key={subModule.processed_module_id}
                      onClick={() => handleSubModuleClick(subModule)}
                      className={`p-3 rounded-lg border transition-all cursor-pointer ${
                        selectedSubModule?.processed_module_id === subModule.processed_module_id
                          ? 'bg-blue-50 border-blue-300 shadow-sm'
                          : 'bg-slate-50 border-slate-200 hover:border-blue-200 hover:bg-slate-100'
                      }`}
                    >
                      <div className="flex items-start justify-between mb-1">
                        <span className="text-xs font-semibold text-blue-600">#{index + 1}</span>
                        <div className="flex gap-1 flex-wrap justify-end">
                          {hasPending && (
                            <span className="text-xs bg-amber-100 text-amber-700 px-1.5 py-0.5 rounded font-medium">
                              Pending
                            </span>
                          )}
                          {subModule.section_type && (
                            <span className="text-xs text-slate-500 bg-white px-2 py-0.5 rounded">
                              {subModule.section_type}
                            </span>
                          )}
                        </div>
                      </div>
                      <p className="text-sm font-medium text-slate-700 leading-tight line-clamp-2">
                        {subModule.title}
                      </p>
                      <p className="text-xs text-slate-500 mt-1">
                        {subModule.content.length} characters
                      </p>
                    </div>
                  );
                })
              )}
            </div>
          </Card>
        </div>

        {/* Center Panel - Content View/Edit/Diff */}
        <div className="lg:col-span-9 flex flex-col">
          <Card className="flex-1 bg-white border-slate-200 overflow-hidden flex flex-col">
            {/* Tabs */}
            {/* <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3"> */}
              {/* <div className="flex gap-2">
                <button
                  onClick={() => { setActiveView('edit'); setIsEditing(true); }}
                  className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
                    activeView === 'edit' ? 'bg-blue-50 text-blue-600' : 'text-slate-600 hover:bg-slate-50'
                  }`}
                >
                  <Edit3 size={16} />
                  Edit Content
                </button>

                <button
                  onClick={() => setActiveView('diff')}
                  className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
                    activeView === 'diff' ? 'bg-blue-50 text-blue-600' : 'text-slate-600 hover:bg-slate-50'
                  }`}
                >
                  <GitCompare size={16} />
                  Compare Changes
                  {currentPending && (
                    <span className="ml-1 w-2 h-2 bg-amber-500 rounded-full"></span>
                  )}
                </button>

                <button
                  onClick={() => setActiveView('final')}
                  className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
                    activeView === 'final' ? 'bg-blue-50 text-blue-600' : 'text-slate-600 hover:bg-slate-50'
                  }`}
                >
                  <Eye size={16} />
                  Live Preview
                </button>
              </div> */}

              
            {/* </div> */}

            {/* Content Area */}
            <div className="flex-1 overflow-y-auto p-4 sm:p-6">
              {!selectedSubModule ? (
                <div className="flex items-center justify-center h-full text-slate-400">
                  <div className="text-center">
                    <FileText size={48} className="mx-auto mb-3 opacity-50" />
                    <p>Select a sub-module to view content</p>
                  </div>
                </div>
              ) : (
                <>
                  {/* ========== EDIT TAB ========== */}
                  {activeView === 'edit' && (
                    <div>
                      <div className="mb-4 pb-3 border-b border-slate-200 flex flex-col gap-3">
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div className="min-w-0 flex-1">
                            <label className="text-sm font-semibold text-slate-700 block mb-1">
                              Editing: {selectedSubModule.title}
                            </label>
                            {isUploader && (
                              <p className="text-xs text-slate-500">
                                Make your changes below. Click "Save Draft" to hold changes, then "Request Approval" to submit for review.
                              </p>
                            )}
                            {isReviewer && (
                              <p className="text-xs text-slate-500">
                                You can make edits to the content. Click "Save Edits" to update, then "Final Approval" to push live.
                              </p>
                            )}
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            {hasUnsavedChanges && (
                              <span className="text-xs text-orange-600 font-medium whitespace-nowrap">● Unsaved changes</span>
                            )}
                            {isUploader && hasUnsavedChanges && (
                              <Button size="sm" variant="outline" onClick={handleSaveChanges} className="border-slate-300">
                                Save Draft
                              </Button>
                            )}
                            {isReviewer && hasUnsavedChanges && activeView === 'edit' && (
                              <Button size="sm" onClick={handleReviewerSave} disabled={submitting} className="bg-blue-600 hover:bg-blue-700">
                                {submitting ? 'Saving...' : 'Save Edits'}
                              </Button>
                            )}
                          </div>
                        </div>

                        <input
                          ref={imageUploadInputRef}
                          type="file"
                          accept="image/*,.png,.jpg,.jpeg,.gif,.webp,.bmp,.svg"
                          className="hidden"
                          onChange={handleImageUpload}
                        />
                        <input
                          ref={videoUploadInputRef}
                          type="file"
                          accept="video/*,.mp4,.mov,.webm,.m4v,.avi"
                          className="hidden"
                          onChange={handleVideoUpload}
                        />
                        <input
                          ref={audioUploadInputRef}
                          type="file"
                          accept="audio/*,.mp3,.wav,.m4a,.aac,.ogg,.flac"
                          className="hidden"
                          onChange={handleAudioUpload}
                        />
                        <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100">
                          <div className="flex items-center gap-3" ref={langDropdownRef}>
                            {language !== 'en' && (
                              <span className="text-xs text-slate-500 flex items-center gap-1.5 min-w-[80px]">
                                {translating ? (
                                  <>
                                    <svg className="animate-spin h-3.5 w-3.5 text-blue-600" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                                    </svg>
                                    <span>Translating...</span>
                                  </>
                                ) : (
                                  <span className="text-xs text-slate-400 font-medium">Translated</span>
                                )}
                              </span>
                            )}
                            <label className="text-sm font-medium text-slate-500">Language:</label>
                            <div className="relative">
                              <button
                                onClick={() => setIsLangDropdownOpen(!isLangDropdownOpen)}
                                className="flex items-center gap-2 px-3 py-1.5 h-9 bg-white border border-slate-200 rounded-xl text-sm font-medium text-slate-700 hover:bg-slate-50 hover:border-slate-300 transition-all shadow-sm focus:outline-none"
                              >
                                <Globe className="h-4 w-4 text-slate-400" />
                                <span>{SUPPORTED_LANGUAGES.find((l) => l.code === language)?.name}</span>
                                <ChevronDown className={clsx("h-4 w-4 text-slate-400 transition-transform duration-200", isLangDropdownOpen && "rotate-180")} />
                              </button>

                              {isLangDropdownOpen && (
                                <div className="absolute right-0 top-full mt-2 w-48 bg-white border border-slate-200 rounded-xl shadow-xl py-1.5 z-50 animate-in fade-in slide-in-from-top-2 duration-150 max-h-64 overflow-y-auto scrollbar-thin">
                                  {SUPPORTED_LANGUAGES.map((lang) => (
                                    <button
                                      key={lang.code}
                                      onClick={() => {
                                        setLanguage(lang.code);
                                        setIsLangDropdownOpen(false);
                                      }}
                                      className={clsx(
                                        "w-full flex items-center justify-between px-3 py-2 text-sm text-left transition-colors",
                                        language === lang.code
                                          ? "bg-blue-50 text-blue-700 font-semibold"
                                          : "text-slate-700 hover:bg-slate-50 hover:text-slate-900"
                                      )}
                                    >
                                      <span>{lang.name}</span>
                                      {language === lang.code && <Check className="h-4 w-4 text-blue-600" />}
                                    </button>
                                  ))}
                                </div>
                              )}
                            </div>
                          </div>

                          <div className="flex items-center gap-2">
                            <Button
                              type="button"
                              size="sm"
                              variant={showStudioPreview ? 'default' : 'outline'}
                              onClick={() => {
                                if (!showStudioPreview) {
                                  syncEditorDomToState();
                                  const tabs = parseStudioPreviewTabs(contentEditableRef.current?.innerHTML ?? editedContent);
                                  setStudioPreviewTab(tabs[0]?.key || 'overview');
                                }
                                setShowStudioPreview((prev) => !prev);
                              }}
                              className={showStudioPreview ? 'bg-indigo-600 hover:bg-indigo-700 text-white' : 'border-slate-300 text-slate-700'}
                            >
                              <Eye size={14} className="mr-1.5" />
                              {showStudioPreview ? 'Back to Editor' : 'Lucid Studio Preview'}
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() => {
                                setShowFindReplace((prev) => !prev);
                                setFindReplaceStatus(null);
                              }}
                              className="border-slate-300 text-slate-700"
                            >
                              Find &amp; Replace
                            </Button>
                          </div>
                        </div>
                      </div>
                      {showFindReplace && (
                        <div className="mb-3 p-3 rounded-lg border border-slate-200 bg-slate-50 flex flex-wrap items-center gap-2">
                          <input
                            type="text"
                            value={findText}
                            onChange={(e) => setFindText(e.target.value)}
                            placeholder="Find text..."
                            className="h-8 px-2.5 text-sm border border-slate-300 rounded-md bg-white focus:outline-none focus:border-blue-500 min-w-[160px]"
                          />
                          <input
                            type="text"
                            value={replaceText}
                            onChange={(e) => setReplaceText(e.target.value)}
                            placeholder="Replace with..."
                            className="h-8 px-2.5 text-sm border border-slate-300 rounded-md bg-white focus:outline-none focus:border-blue-500 min-w-[160px]"
                          />
                          <label className="flex items-center gap-1.5 text-xs text-slate-600 select-none cursor-pointer">
                            <input
                              type="checkbox"
                              checked={findCaseSensitive}
                              onChange={(e) => setFindCaseSensitive(e.target.checked)}
                              className="rounded border-slate-300"
                            />
                            Case sensitive
                          </label>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={handleReplaceInCurrent}
                            disabled={!findText || findReplaceBusy}
                            className="h-8 text-xs"
                          >
                            Replace &amp; Save Current
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            onClick={handleReplaceInAllSubModules}
                            disabled={!findText || findReplaceBusy}
                            className="h-8 text-xs bg-blue-600 hover:bg-blue-700 text-white"
                          >
                            {findReplaceBusy ? 'Saving...' : 'Replace & Save All Modules'}
                          </Button>
                          {findReplaceStatus && (
                            <span className="text-xs text-slate-600 ml-1">{findReplaceStatus}</span>
                          )}
                        </div>
                      )}
                      {showStudioPreview && (() => {
                        const previewTabs = parseStudioPreviewTabs(editedContent);
                        const activeGroup = previewTabs.find((g) => g.key === studioPreviewTab) || previewTabs[0];
                        return (
                          <div className="border-2 border-indigo-200 rounded-lg bg-white p-4 sm:p-6 mb-4">
                            <div className="flex items-center justify-between mb-3 pb-2 border-b border-slate-200">
                              <span className="text-xs font-semibold uppercase tracking-wide text-indigo-600">
                                Lucid Studio Preview ({previewTabs.length} {previewTabs.length === 1 ? 'tab' : 'tabs'})
                              </span>
                              <span className="text-xs text-slate-500">
                                Verify all sections appear as tabs before saving
                              </span>
                            </div>
                            <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3 mb-4">
                              {previewTabs.map((tab) => (
                                <button
                                  key={tab.key}
                                  type="button"
                                  onClick={() => setStudioPreviewTab(tab.key)}
                                  className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                                    activeGroup?.key === tab.key
                                      ? 'bg-blue-600 text-white'
                                      : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                                  }`}
                                >
                                  {tab.label}
                                </button>
                              ))}
                            </div>
                            {activeGroup ? (
                              <div className="space-y-4">
                                {activeGroup.items.map((item, idx) => (
                                  <div
                                    key={idx}
                                    className="prose prose-sm max-w-none p-4 rounded-lg border border-slate-200 bg-slate-50/50
                                      prose-img:mx-auto prose-img:block prose-img:max-w-[480px] prose-img:w-auto prose-img:h-auto prose-img:max-h-[360px] prose-img:object-contain prose-img:rounded-lg prose-img:border-2 prose-img:border-black"
                                    dangerouslySetInnerHTML={{ __html: item.content }}
                                  />
                                ))}
                              </div>
                            ) : (
                              <p className="text-sm text-slate-500">No sections detected.</p>
                            )}
                          </div>
                        );
                      })()}
                      <style>{`
                        .hitl-editor-content > section {
                          position: relative;
                          border: 1.5px dashed #cbd5e1;
                          border-radius: 10px;
                          padding: 28px 16px 16px 16px;
                          margin-bottom: 20px;
                          background: #fafcff;
                        }
                        .hitl-editor-content > section::before {
                          content: 'Module Section';
                          position: absolute;
                          top: -10px;
                          left: 12px;
                          background: #e2e8f0;
                          color: #334155;
                          font-size: 11px;
                          font-weight: 600;
                          padding: 1px 8px;
                          border-radius: 9999px;
                        }
                        .hitl-editor-content > section.learning-objectives::before {
                          content: 'Learning Objectives (Overview Tab)';
                          background: #dbeafe;
                          color: #1e40af;
                        }
                        .hitl-editor-content > section.activity::before {
                          content: 'Activity';
                          background: #fef3c7;
                          color: #92400e;
                        }
                        .hitl-editor-content > section.module-summary::before {
                          content: 'Module Summary Tab';
                          background: #dcfce7;
                          color: #166534;
                        }
                      `}</style>
                      <div className={showStudioPreview ? 'hidden' : 'relative'}>
                        {selectedMediaElement && selectedMediaPos && language === 'en' && (
                          <div
                            style={{
                              top: `${selectedMediaPos.top}px`,
                              left: `${selectedMediaPos.left}px`,
                              transform: 'translateX(-100%)',
                            }}
                            className="absolute z-20 flex items-center gap-1.5"
                          >
                            <button
                              type="button"
                              onMouseDown={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                handleEditSelectedMediaCaption();
                              }}
                              className="px-2.5 py-1 rounded-md bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium shadow-md transition-colors whitespace-nowrap"
                            >
                              Edit Caption
                            </button>
                            <button
                              type="button"
                              onMouseDown={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                handleDeleteSelectedMedia();
                              }}
                              className="px-2.5 py-1 rounded-md bg-red-600 hover:bg-red-700 text-white text-xs font-medium shadow-md transition-colors whitespace-nowrap"
                            >
                              Delete Media
                            </button>
                          </div>
                        )}
                        {translating && (
                          <div className="absolute inset-0 bg-white/70 backdrop-blur-[1px] flex flex-col items-center justify-center gap-3 z-10 rounded-lg border-2 border-blue-200 animate-fade-in">
                            <svg className="animate-spin h-8 w-8 text-blue-600" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                            </svg>
                            <span className="text-sm font-medium text-slate-600">Translating module content...</span>
                          </div>
                        )}
                        <div
                          ref={contentEditableRef}
                          contentEditable={language === 'en'}
                          onClick={handleEditorClick}
                          onKeyDown={handleEditorKeyDown}
                          onMouseUp={saveCurrentSelection}
                          onKeyUp={saveCurrentSelection}
                          onInput={handleContentEditableChange}
                          onBlur={handleContentEditableChange}
                          suppressContentEditableWarning={true}
                          className="hitl-editor-content prose prose-sm max-w-none min-h-[500px] p-3 sm:p-6 border-2 border-blue-200 rounded-lg focus:outline-none focus:border-blue-400 bg-white
                            prose-headings:font-bold prose-headings:text-[#1E293B]
                            prose-h1:text-3xl prose-h1:mb-6 prose-h1:mt-8
                            prose-h2:text-2xl prose-h2:mb-4 prose-h2:mt-6 prose-h2:pb-2 prose-h2:border-b prose-h2:border-slate-200
                            prose-h3:text-xl prose-h3:mb-3 prose-h3:mt-4
                            prose-h4:text-lg prose-h4:mb-2 prose-h4:mt-3
                            prose-p:text-slate-700 prose-p:leading-relaxed prose-p:mb-4
                            prose-strong:text-slate-900 prose-strong:font-semibold
                            prose-ul:list-decimal prose-ul:ml-6 prose-ul:mb-4
                            prose-ol:list-decimal prose-ol:ml-6 prose-ol:mb-4
                            prose-li:text-slate-700 prose-li:mb-2
                            prose-blockquote:border-l-4 prose-blockquote:border-blue-500 prose-blockquote:pl-4 prose-blockquote:italic prose-blockquote:bg-blue-50 prose-blockquote:py-2 prose-blockquote:my-4
                            prose-table:w-full prose-table:border-collapse prose-table:my-6
                            prose-thead:bg-slate-100
                            prose-th:border prose-th:border-slate-300 prose-th:px-4 prose-th:py-3 prose-th:text-left prose-th:font-semibold prose-th:text-slate-900
                            prose-td:border prose-td:border-slate-200 prose-td:px-4 prose-td:py-3 prose-td:text-slate-700
                            prose-img:rounded-lg prose-img:shadow-md prose-img:my-6"
                        />
                      </div>
                      <div className="mt-4 p-3 bg-blue-50 border border-blue-200 rounded-lg">
                        <p className="text-xs text-blue-800">
                          <strong>💡 Editing Tips:</strong> Click anywhere to start editing. Use Ctrl+B for bold and Ctrl+I for italic. Use the embed buttons to insert image, video, and audio blocks between text sections. Uploaded image, video, and audio files are saved to storage and inserted as public bucket links.
                        </p>
                      </div>
                    </div>
                  )}

                  {/* ========== DIFF / COMPARE TAB ========== */}
                  {activeView === 'diff' && (
                    <div>
                      <div className="mb-6 pb-4 border-b border-slate-200">
                        <h2 className="text-lg font-bold text-[#1E293B] mb-1">Compare Changes: {selectedSubModule.title}</h2>
                        <p className="text-xs text-slate-500">
                          Side-by-side comparison of the current live content and the proposed changes.
                        </p>
                      </div>

                      {currentPending ? (
                        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                          {/* Left: Current Live */}
                          <div>
                            <div className="flex items-center gap-2 mb-3">
                              <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-slate-100 text-slate-700 border border-slate-200">
                                <Eye size={12} className="mr-1" />
                                Current Live Content
                              </span>
                            </div>
                            <div className="border border-slate-200 rounded-lg p-4 bg-slate-50 max-h-[600px] overflow-y-auto">
                              <ContentRenderer htmlContent={selectedSubModule.content} />
                            </div>
                          </div>

                          {/* Right: Proposed Changes */}
                          <div>
                            <div className="flex items-center gap-2 mb-3">
                              <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-100 text-amber-700 border border-amber-200">
                                <Edit3 size={12} className="mr-1" />
                                Proposed Changes (In Review)
                              </span>
                              <span className="text-xs text-slate-400">
                                {new Date(currentPending.created_at).toLocaleString()}
                              </span>
                            </div>
                            <div className="border-2 border-amber-300 rounded-lg p-4 bg-amber-50/30 max-h-[600px] overflow-y-auto">
                              <ContentRenderer htmlContent={currentPending.content} />
                            </div>
                          </div>

                          {/* Right: Proposed Changes */}
                          <div>
                            <div className="flex items-center gap-2 mb-3">
                              <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-100 text-amber-700 border border-amber-200">
                                <Edit3 size={12} className="mr-1" />
                                Proposed Changes (In Review)
                              </span>
                              <span className="text-xs text-slate-400">
                                {new Date(currentPending.created_at).toLocaleString()}
                              </span>
                            </div>
                            <div className="border-2 border-amber-300 rounded-lg p-4 bg-amber-50/30 max-h-[600px] overflow-y-auto">
                              <ContentRenderer htmlContent={currentPending.content} />
                            </div>
                          </div>
                        </div>
                      ) : (
                        <div className="flex flex-col items-center justify-center py-16 text-slate-400">
                          <GitCompare size={48} className="mb-4 opacity-50" />
                          <p className="font-medium text-slate-600 mb-1">No pending changes to compare</p>
                          <p className="text-sm text-center">
                            {isUploader
                              ? 'Edit the content and click "Request Approval" to create a review request.'
                              : 'No review requests have been submitted for this sub-module yet.'
                            }
                          </p>
                        </div>
                      )}
                    </div>
                  )}

                  {/* ========== LIVE PREVIEW TAB ========== */}
                  {activeView === 'final' && (
                    <div>
                      <div className="mb-6 pb-4 border-b border-slate-200">
                        <div className="flex items-center gap-3 mb-2">
                          <h2 className="text-2xl font-bold text-[#1E293B]">{selectedSubModule.title}</h2>
                          <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-green-50 text-green-700 border border-green-200">
                            Live
                          </span>
                        </div>
                        {selectedSubModule.section_type && (
                          <span className="inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold bg-slate-100 text-slate-700">
                            {selectedSubModule.section_type}
                          </span>
                        )}
                        <p className="text-xs text-slate-500 mt-2">
                          This is the content currently visible to employees.
                        </p>
                      </div>
                      <ContentRenderer htmlContent={selectedSubModule.content} />
                    </div>
                  )}
                </>
              )}
            </div>
          </Card>
        </div>
      </div>

      {activeView === 'edit' && selectedSubModule && (
        <aside
          onMouseEnter={() => setIsMediaPanelCollapsed(false)}
          onMouseLeave={() => setIsMediaPanelCollapsed(true)}
          className={`fixed bottom-28 right-4 z-40 lg:bottom-auto lg:top-1/2 lg:-translate-y-1/2 transition-all duration-200 ${isMediaPanelCollapsed ? 'w-14' : 'w-[240px]'}`}
        >
          <Card className="overflow-hidden border-slate-200 bg-white/95 backdrop-blur shadow-xl">
            <div className="flex items-center justify-between gap-3 border-b border-slate-200 p-3">
              {!isMediaPanelCollapsed ? (
                <div>
                  <p className="text-xs font-semibold text-slate-500 uppercase tracking-wide">Media Tools</p>
                  <p className="text-sm font-semibold text-slate-800 mt-1">Insert Module Media</p>
                </div>
              ) : (
                <div className="flex flex-col items-center gap-2 py-1 text-slate-600">
                  <Video size={14} />
                  <Music2 size={14} />
                  <ImageIcon size={14} />
                </div>
              )}
              <button
                type="button"
                onMouseDown={handleToolbarMouseDown}
                onClick={() => setIsMediaPanelCollapsed((value) => !value)}
                className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                aria-label={isMediaPanelCollapsed ? 'Expand media tools' : 'Collapse media tools'}
              >
                {isMediaPanelCollapsed ? <ChevronLeft size={16} /> : <ChevronRight size={16} />}
              </button>
            </div>

            {!isMediaPanelCollapsed && (
              <div className="p-3 space-y-2">
                <div className="space-y-1.5">
                  <button
                    type="button"
                    onMouseDown={handleToolbarMouseDown}
                    onClick={() => setActiveMediaMenu(activeMediaMenu === 'video' ? null : 'video')}
                    className="w-full flex items-center justify-between rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <span className="inline-flex items-center gap-2">
                      <Video size={14} />
                      Video
                    </span>
                    <span className="text-xs text-slate-500">Choose</span>
                  </button>
                  {activeMediaMenu === 'video' && (
                    <div className="grid grid-cols-2 gap-1.5">
                      <button
                        type="button"
                        onMouseDown={handleToolbarMouseDown}
                        onClick={() => handleMediaSourceClick('video', 'local')}
                        disabled={isUploadingVideo}
                        className="rounded-md border border-slate-300 px-2 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                      >
                        {isUploadingVideo ? 'Uploading...' : 'Local'}
                      </button>
                      <button
                        type="button"
                        onMouseDown={handleToolbarMouseDown}
                        onClick={() => handleMediaSourceClick('video', 'link')}
                        className="inline-flex items-center justify-center gap-1 rounded-md border border-slate-300 px-2 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        <Link2 size={12} />
                        Link
                      </button>
                    </div>
                  )}
                </div>

                <div className="space-y-1.5">
                  <button
                    type="button"
                    onMouseDown={handleToolbarMouseDown}
                    onClick={() => setActiveMediaMenu(activeMediaMenu === 'audio' ? null : 'audio')}
                    className="w-full flex items-center justify-between rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <span className="inline-flex items-center gap-2">
                      <Music2 size={14} />
                      Audio
                    </span>
                    <span className="text-xs text-slate-500">Choose</span>
                  </button>
                  {activeMediaMenu === 'audio' && (
                    <div className="grid grid-cols-2 gap-1.5">
                      <button
                        type="button"
                        onMouseDown={handleToolbarMouseDown}
                        onClick={() => handleMediaSourceClick('audio', 'local')}
                        disabled={isUploadingAudio}
                        className="rounded-md border border-slate-300 px-2 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                      >
                        {isUploadingAudio ? 'Uploading...' : 'Local'}
                      </button>
                      <button
                        type="button"
                        onMouseDown={handleToolbarMouseDown}
                        onClick={() => handleMediaSourceClick('audio', 'link')}
                        className="inline-flex items-center justify-center gap-1 rounded-md border border-slate-300 px-2 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        <Link2 size={12} />
                        Link
                      </button>
                    </div>
                  )}
                </div>

                <div className="space-y-1.5">
                  <button
                    type="button"
                    onMouseDown={handleToolbarMouseDown}
                    onClick={() => setActiveMediaMenu(activeMediaMenu === 'image' ? null : 'image')}
                    className="w-full flex items-center justify-between rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <span className="inline-flex items-center gap-2">
                      <ImageIcon size={14} />
                      Image
                    </span>
                    <span className="text-xs text-slate-500">Choose</span>
                  </button>
                  {activeMediaMenu === 'image' && (
                    <div className="grid grid-cols-2 gap-1.5">
                      <button
                        type="button"
                        onMouseDown={handleToolbarMouseDown}
                        onClick={() => handleMediaSourceClick('image', 'local')}
                        disabled={isUploadingImage}
                        className="rounded-md border border-slate-300 px-2 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                      >
                        {isUploadingImage ? 'Uploading...' : 'Local'}
                      </button>
                      <button
                        type="button"
                        onMouseDown={handleToolbarMouseDown}
                        onClick={() => handleMediaSourceClick('image', 'link')}
                        className="inline-flex items-center justify-center gap-1 rounded-md border border-slate-300 px-2 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        <Link2 size={12} />
                        Link
                      </button>
                    </div>
                  )}
                </div>

                <div className="pt-2 mt-1 border-t border-slate-200">
                  <button
                    type="button"
                    onClick={handleExportAsPdf}
                    disabled={isExportingPdf}
                    className="w-full inline-flex items-center justify-center gap-2 rounded-md border border-blue-300 bg-blue-50 px-3 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-100 disabled:opacity-60"
                  >
                    <Download size={14} />
                    {isExportingPdf ? 'Exporting PDF...' : 'Export as PDF'}
                  </button>
                </div>
              </div>
            )}
          </Card>
        </aside>
      )}

      {/* Footer Actions */}
      {/* <footer className="fixed bottom-0 left-0 right-0 bg-white border-t border-slate-200 px-8 py-4 z-50"> */}
      <footer className="fixed bottom-0 left-0 right-0 lg:left-[var(--sidebar-width,0px)] bg-white border-t border-slate-200 px-4 sm:px-8 py-4 z-50">
        <div className="flex items-center justify-center sm:justify-end">
          <div className="flex items-center gap-2 sm:gap-3 w-full sm:w-auto">
            {/* ADMIN: Request Approval button */}
            {isUploader && (
              <Button
                onClick={handleRequestApproval}
                disabled={submitting || hasPendingReview}
                className="bg-purple-600 hover:bg-purple-700 text-white disabled:bg-purple-300 flex-1 sm:flex-none"
              >
                <Upload size={16} className="mr-2" />
                {submitting ? 'Submitting...' : hasPendingReview ? 'Approval Pending' : 'Request Approval'}
              </Button>
            )}

            {/* REVIEWER: Reject button */}
            {isReviewer && hasPendingReview && (
              <Button
                variant="outline"
                onClick={handleReject}
                disabled={submitting}
                className="text-red-600 border-red-200 hover:bg-red-50 flex-1 sm:flex-none"
              >
                <XCircle size={16} className="mr-2" />
                Reject Changes
              </Button>
            )}

            {/* REVIEWER: Final Approval button */}
            {isReviewer && hasPendingReview && (
              <Button
                onClick={handleFinalApproval}
                disabled={submitting}
                className="bg-green-600 hover:bg-green-700 text-white flex-1 sm:flex-none"
              >
                <CheckCircle size={16} className="mr-2" />
                {submitting ? 'Approving...' : 'Final Approval'}
              </Button>
            )}
          </div>
        </div>
      </footer>
    </div>
  );
}
