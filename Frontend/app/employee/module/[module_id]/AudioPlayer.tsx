import React, { useState } from "react";
import { sharedDataClient } from "@/lib/data-client";
import { fetchWithAuth } from "@/lib/fetch-with-auth";
import { useContentTracking } from "@/hooks/use-content-tracking";

interface AudioPlayerProps {
  employeeId: string;
  processedModuleId: string;
  moduleId: string;
  audioUrl: string;
  /** Language of the audio file being played (for consumption insights). */
  language?: string;
  onTimeUpdate?: (current: number, duration: number, playbackRate: number) => void;
  onPlayExtra?: () => void;
  className?: string;
}

const API_URL = process.env.NEXT_PUBLIC_BACKEND_URL;


export default function AudioPlayer({ employeeId, processedModuleId, moduleId, audioUrl, language, onTimeUpdate, onPlayExtra, className }: AudioPlayerProps) {
  const [audioEl, setAudioEl] = useState<HTMLAudioElement | null>(null);
  useContentTracking(audioEl, "podcast", processedModuleId, language);

  const handlePlay = async () => {
    if (onPlayExtra) onPlayExtra();
    await fetchWithAuth(`${API_URL}/api/module-progress`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-User-ID': employeeId,
      },
      body: JSON.stringify({
        user_id: employeeId,
        processed_module_id: processedModuleId,
        module_id: moduleId,
        // View-only: creates the row (started_at) without touching scores or listen time.
        // audio_listen_duration is maintained by the backend from tracked listening sessions.
        viewOnly: true,
      }),
    });
    sharedDataClient.invalidateByPrefix("v1|dashboard");
    sharedDataClient.invalidateByPrefix("v1|training-plan");
  };

  const handleEnded = () => {
    // Listen time is recorded from tracked sessions (see use-content-tracking); the audio length
    // must not overwrite it.
    sharedDataClient.invalidateByPrefix("v1|dashboard");
    sharedDataClient.invalidateByPrefix("v1|training-plan");
  };

  return (
    <audio
      controls
      src={audioUrl}
      className={className || "w-full"}
      ref={setAudioEl}
      onPlay={handlePlay}
      onTimeUpdate={() => {
        if (!audioEl) return;
        const playbackRate = audioEl.playbackRate || 1.0;
        onTimeUpdate?.(audioEl.currentTime, audioEl.duration || 0, playbackRate);
      }}
      onEnded={handleEnded}
    >
      Your browser does not support the audio element.
    </audio>
  );
}
