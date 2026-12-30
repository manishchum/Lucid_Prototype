"use client";

import { useEffect } from "react";
import { contentTracker, toServerLanguage, type ContentType } from "@/lib/content-tracker";

/**
 * Track consumption of an <audio>/<video> element for insights.
 * Pass the element via state (callback ref) so the effect re-binds when it mounts/unmounts.
 */
export function useContentTracking(
  element: HTMLMediaElement | null,
  contentType: ContentType,
  processedModuleId: string | null | undefined,
  language: string | null | undefined,
): void {
  useEffect(() => {
    if (!element || !processedModuleId) return;
    const meta = {
      processedModuleId,
      contentType,
      language: toServerLanguage(language),
    };
    const report = () =>
      contentTracker.onUpdate(contentType, meta, {
        positionSec: element.currentTime,
        durationSec: Number.isFinite(element.duration) ? element.duration : 0,
        playing: !element.paused && !element.ended,
        rate: element.playbackRate,
      });

    // "ratechange" also reports so a speed change is applied to the next position delta right away.
    const events = ["timeupdate", "play", "pause", "ended", "ratechange"] as const;
    events.forEach((e) => element.addEventListener(e, report));
    return () => {
      events.forEach((e) => element.removeEventListener(e, report));
      contentTracker.close(contentType);
    };
  }, [element, contentType, processedModuleId, language]);
}
