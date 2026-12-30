'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Loader2, Pause, Play, Volume2 } from 'lucide-react';
import { fetchEvaluationRecordingBlobUrl } from '@/lib/voice/evaluations-api';

interface RecordingPlayerProps {
  signedUrl?: string | null;
  interactionId?: string | null;
  appId?: string | null;
  fallbackDurationSeconds?: number | null;
}

const SPEED_OPTIONS = [1, 1.25, 1.5, 2] as const;

function formatTime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00';
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}

export function RecordingPlayer({
  signedUrl,
  interactionId,
  appId,
  fallbackDurationSeconds,
}: RecordingPlayerProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [resolvedSrc, setResolvedSrc] = useState<string | null>(signedUrl || null);
  const [fetchingAudio, setFetchingAudio] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState<number>(fallbackDurationSeconds || 0);
  const [speed, setSpeed] = useState<number>(1);
  const [loadError, setLoadError] = useState(false);

  // Resolve audio source: prefer Supabase signedUrl, otherwise fetch via authenticated Sarvam proxy
  useEffect(() => {
    let active = true;
    let createdBlobUrl: string | null = null;

    setPlaying(false);
    setCurrentTime(0);
    setDuration(fallbackDurationSeconds || 0);
    setLoadError(false);

    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
    }

    if (signedUrl) {
      setResolvedSrc(signedUrl);
      setFetchingAudio(false);
      return;
    }

    if (!interactionId) {
      setResolvedSrc(null);
      setFetchingAudio(false);
      return;
    }

    setResolvedSrc(null);
    setFetchingAudio(true);

    fetchEvaluationRecordingBlobUrl(interactionId, appId)
      .then((blobUrl) => {
        if (!active) {
          if (blobUrl) URL.revokeObjectURL(blobUrl);
          return;
        }
        createdBlobUrl = blobUrl;
        setResolvedSrc(blobUrl);
      })
      .catch(() => {
        if (active) setLoadError(true);
      })
      .finally(() => {
        if (active) setFetchingAudio(false);
      });

    return () => {
      active = false;
      if (createdBlobUrl) {
        URL.revokeObjectURL(createdBlobUrl);
      }
    };
  }, [signedUrl, interactionId, appId, fallbackDurationSeconds]);

  useEffect(() => {
    if (audioRef.current) {
      audioRef.current.playbackRate = speed;
    }
  }, [speed, resolvedSrc]);

  const togglePlay = async () => {
    const audio = audioRef.current;
    if (!audio || !resolvedSrc) return;
    if (playing) {
      audio.pause();
      setPlaying(false);
    } else {
      try {
        await audio.play();
        setPlaying(true);
      } catch {
        setLoadError(true);
      }
    }
  };

  const handleSeek = (e: React.ChangeEvent<HTMLInputElement>) => {
    const next = Number(e.target.value);
    setCurrentTime(next);
    if (audioRef.current) {
      audioRef.current.currentTime = next;
    }
  };

  if (fetchingAudio) {
    return (
      <div className="px-4 py-2.5 bg-slate-50 border-b border-slate-200 flex items-center text-xs text-slate-500">
        <span className="inline-flex items-center gap-1.5">
          <Loader2 className="w-3.5 h-3.5 animate-spin text-[#2563EB]" />
          Loading call recording...
        </span>
      </div>
    );
  }

  if (!resolvedSrc) {
    return (
      <div className="px-4 py-2.5 bg-slate-50 border-b border-slate-200 flex items-center justify-between text-xs text-slate-500">
        <span className="inline-flex items-center gap-1.5">
          <Volume2 className="w-3.5 h-3.5 text-slate-400" />
          No recording available for this call
        </span>
      </div>
    );
  }

  const effectiveDuration = duration > 0 ? duration : fallbackDurationSeconds || 0;

  return (
    <div className="px-4 py-2.5 bg-slate-50 border-b border-slate-200 space-y-1.5">
      <audio
        ref={audioRef}
        src={resolvedSrc}
        preload="metadata"
        onLoadedMetadata={(e) => {
          const d = e.currentTarget.duration;
          if (Number.isFinite(d) && d > 0) setDuration(d);
        }}
        onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
        onEnded={() => setPlaying(false)}
        onError={() => {
          setPlaying(false);
          setLoadError(true);
        }}
      />

      <div className="flex items-center gap-2.5">
        <button
          type="button"
          onClick={togglePlay}
          disabled={loadError}
          aria-label={playing ? 'Pause recording' : 'Play recording'}
          className="w-7 h-7 rounded-full bg-[#2563EB] hover:bg-blue-700 text-white flex items-center justify-center shrink-0 transition-colors disabled:opacity-40"
        >
          {playing ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5 ml-0.5" />}
        </button>

        <div className="flex-1 flex items-center gap-2 min-w-0">
          <input
            type="range"
            min={0}
            max={effectiveDuration || 100}
            step={0.1}
            value={Math.min(currentTime, effectiveDuration || 100)}
            onChange={handleSeek}
            disabled={loadError || effectiveDuration <= 0}
            aria-label="Recording progress"
            className="w-full h-1.5 accent-[#2563EB] cursor-pointer"
          />
          <span className="text-[11px] font-mono text-slate-600 shrink-0 tabular-nums">
            {formatTime(currentTime)} / {formatTime(effectiveDuration)}
          </span>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {SPEED_OPTIONS.map((opt) => (
            <button
              key={opt}
              type="button"
              onClick={() => setSpeed(opt)}
              className={`px-1.5 py-0.5 rounded text-[11px] font-medium transition-colors ${
                speed === opt
                  ? 'bg-[#2563EB] text-white'
                  : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-100'
              }`}
            >
              {opt}x
            </button>
          ))}
        </div>
      </div>

      {loadError && (
        <p className="text-[11px] text-red-600">Unable to load call recording.</p>
      )}
    </div>
  );
}
