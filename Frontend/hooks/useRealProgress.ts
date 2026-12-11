"use client";

import { useEffect, useState } from "react";

interface UseRealProgressOptions {
  /** Whether loading is still active */
  active: boolean;
  /** Number of completed real milestones (e.g. auth + API requests) */
  completed: number;
  /** Total number of real milestones */
  total: number;
  /**
   * Milliseconds to keep the loader visible at 100% so the splash droplet
   * animation completes before revealing the page (default: 450ms).
   */
  holdMs?: number;
}

/**
 * Tracks real milestone-based loading progress (0-100%) without fake timers.
 * Holds briefly at 100% when loading finishes so the liquid splash animation
 * can play before unmounting the loader.
 */
export function useRealProgress({
  active,
  completed,
  total,
  holdMs = 450,
}: UseRealProgressOptions) {
  const [show, setShow] = useState(active);

  const progress = !active
    ? 100
    : total > 0
      ? Math.min(99, Math.max(0, Math.round((completed / total) * 100)))
      : 0;

  useEffect(() => {
    if (active) {
      setShow(true);
      return;
    }

    const timeout = setTimeout(() => {
      setShow(false);
    }, holdMs);

    return () => clearTimeout(timeout);
  }, [active, holdMs]);

  return { progress, show };
}
