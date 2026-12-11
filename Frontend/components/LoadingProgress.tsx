"use client";

import React, { useEffect, useRef } from "react";

interface DropletSpec {
  targetX: number;
  peakY: number;
  baseRadius: number;
  squashStretch: boolean;
}

const BASE_DIAMETER = 240;
const SPLASH_DURATION_MS = 400;

const DROPLETS: DropletSpec[] = [
  { targetX: -12, peakY: 16, baseRadius: 3.4, squashStretch: false },
  { targetX: 0, peakY: 24, baseRadius: 5.2, squashStretch: true },
  { targetX: 14, peakY: 12, baseRadius: 4.1, squashStretch: false },
];

export interface LoadingProgressProps {
  label?: string;
  sublabel?: string;
  /**
   * Real progress percentage (0-100).
   * When omitted (e.g. inside a <Suspense> fallback), renders a gentle
   * indeterminate liquid wave without fake percentage numbers.
   */
  progress?: number;
  /** Diameter of the circular loader in px (default: 150) */
  size?: number;
  /** Whether to fill the full viewport (default: true). Set false for section/card loaders. */
  fullScreen?: boolean;
  className?: string;
}

export function LoadingProgress({
  label = "Loading your dashboard",
  sublabel,
  progress,
  size = 150,
  fullScreen = true,
  className = "",
}: LoadingProgressProps) {
  const isDeterminate = typeof progress === "number" && !Number.isNaN(progress);
  const clampedTarget = isDeterminate
    ? Math.max(0, Math.min(100, progress))
    : 50;

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const animRef = useRef({
    displayProgress: clampedTarget,
    targetProgress: clampedTarget,
    isDeterminate,
    wavePhase: 0,
    splashElapsed: -1,
    hasSplashedForCurrent100: false,
    lastTimestamp: 0,
    size,
  });

  useEffect(() => {
    const s = animRef.current;
    s.isDeterminate = isDeterminate;
    s.targetProgress = clampedTarget;
    if (clampedTarget < 100) {
      s.hasSplashedForCurrent100 = false;
    }
  }, [clampedTarget, isDeterminate]);

  useEffect(() => {
    animRef.current.size = size;
  }, [size]);

  useEffect(() => {
    let rafId = 0;

    const renderFrame = (timestamp: number) => {
      const canvas = canvasRef.current;
      const s = animRef.current;

      if (!s.lastTimestamp) {
        s.lastTimestamp = timestamp;
      }
      const rawDt = Math.min(timestamp - s.lastTimestamp, 50);
      s.lastTimestamp = timestamp;

      // Gentle continuous wave motion
      s.wavePhase += (rawDt / 1000) * 3.4;

      // Smoothly ease visual fill toward real targetProgress
      const diff = s.targetProgress - s.displayProgress;
      if (Math.abs(diff) < 0.25) {
        s.displayProgress = s.targetProgress;
      } else {
        // Exponential ease-out (~180ms settle)
        const factor = 1 - Math.exp(-rawDt / 120);
        s.displayProgress += diff * factor;
      }

      // Trigger splash once when visual progress reaches 100% in determinate mode
      if (
        s.isDeterminate &&
        s.targetProgress >= 100 &&
        s.displayProgress >= 99.5 &&
        !s.hasSplashedForCurrent100
      ) {
        s.displayProgress = 100;
        s.hasSplashedForCurrent100 = true;
        s.splashElapsed = 0;
      }

      // Advance splash physics
      if (s.splashElapsed >= 0) {
        s.splashElapsed += rawDt;
        if (s.splashElapsed >= SPLASH_DURATION_MS) {
          s.splashElapsed = -1;
        }
      }

      if (canvas) {
        const ctx = canvas.getContext("2d");
        if (ctx) {
          const diameter = s.size;
          const scale = diameter / BASE_DIAMETER;

          const padTop = Math.round(44 * scale);
          const padSide = Math.round(24 * scale);
          const padBottom = Math.round(12 * scale);

          const logicalWidth = diameter + padSide * 2;
          const logicalHeight = diameter + padTop + padBottom;
          const dpr = window.devicePixelRatio || 1;

          const targetW = Math.round(logicalWidth * dpr);
          const targetH = Math.round(logicalHeight * dpr);
          if (canvas.width !== targetW || canvas.height !== targetH) {
            canvas.width = targetW;
            canvas.height = targetH;
          }

          ctx.save();
          ctx.scale(dpr, dpr);
          ctx.clearRect(0, 0, logicalWidth, logicalHeight);

          const cx = logicalWidth / 2;
          const cy = padTop + diameter / 2;
          const radius = diameter / 2;
          const circleTop = cy - radius;
          const circleBottom = cy + radius;

          // --- CLIPPED CIRCLE INTERIOR ---
          ctx.save();
          ctx.beginPath();
          ctx.arc(cx, cy, radius, 0, Math.PI * 2);
          ctx.clip();

          // Unfilled background
          ctx.fillStyle = "#B5B5B5";
          ctx.fillRect(cx - radius, circleTop, diameter, diameter);

          const pct = s.displayProgress / 100;

          if (pct >= 1) {
            ctx.fillStyle = "#4A98F7";
            ctx.fillRect(cx - radius, circleTop, diameter, diameter);
          } else if (pct > 0) {
            const maxAmp = 14 * scale;
            const taper = s.isDeterminate ? Math.sin(Math.PI * pct) : 0.75;
            const amplitude = maxAmp * taper;
            const waterY = circleBottom - pct * diameter;

            const drawWave = (
              color: string,
              wavelengthsAcross: number,
              phaseOffset: number,
              ampMultiplier: number,
              yOffset: number
            ) => {
              ctx.beginPath();
              const startX = cx - radius - 2;
              const endX = cx + radius + 2;
              const freq = (Math.PI * 2 * wavelengthsAcross) / diameter;
              const amp = amplitude * ampMultiplier;

              ctx.moveTo(startX, circleBottom + 4);
              for (let x = startX; x <= endX; x += 2) {
                const relX = x - (cx - radius);
                const y =
                  waterY +
                  yOffset +
                  Math.sin(relX * freq + s.wavePhase + phaseOffset) * amp;
                ctx.lineTo(x, y);
              }
              ctx.lineTo(endX, circleBottom + 4);
              ctx.closePath();
              ctx.fillStyle = color;
              ctx.fill();
            };

            const backPhaseOffset = (140 * Math.PI) / 180;
            drawWave("#367CE0", 1.05, backPhaseOffset, 0.95, -1.5 * scale);
            drawWave("#4A98F7", 1.0, 0, 1.0, 0);
          }

          ctx.restore();

          // --- UNCLIPPED 100% SPLASH DROPLETS ---
          if (s.splashElapsed >= 0) {
            const t = Math.min(1, s.splashElapsed / SPLASH_DURATION_MS);
            const arc = Math.max(0, 4 * t * (1 - t));
            const xEase = 1 - Math.pow(1 - t, 2);
            const alpha = t < 0.55 ? 1 : Math.max(0, 1 - (t - 0.55) / 0.45);
            const sizeScale =
              t < 0.3
                ? 0.7 + (t / 0.3) * 0.3
                : Math.max(0.15, 1 - ((t - 0.3) / 0.7) * 0.75);

            ctx.save();
            ctx.fillStyle = "#4A98F7";
            ctx.globalAlpha = alpha;

            for (const drop of DROPLETS) {
              const dx = cx + drop.targetX * scale * xEase;
              const dy = circleTop + 2 * scale - drop.peakY * scale * arc;
              const r = drop.baseRadius * scale * sizeScale;

              ctx.save();
              ctx.translate(dx, dy);

              if (drop.squashStretch) {
                const velocityFactor = Math.abs(1 - 2 * t);
                const scaleY = 0.92 + velocityFactor * 0.32;
                const scaleX = 1 / Math.sqrt(scaleY);
                ctx.scale(scaleX, scaleY);
              }

              ctx.beginPath();
              ctx.arc(0, 0, r, 0, Math.PI * 2);
              ctx.fill();
              ctx.restore();
            }

            ctx.restore();
          }

          // --- CENTERED PERCENTAGE TYPOGRAPHY (only when real progress is provided) ---
          if (s.isDeterminate) {
            const roundedPct = Math.round(s.displayProgress);
            const fontSize = Math.round(52 * scale);
            ctx.save();
            ctx.font = `700 ${fontSize}px 'Fredoka', ui-rounded, 'SF Pro Rounded', system-ui, sans-serif`;
            ctx.fillStyle = "#FFFFFF";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(`${roundedPct}%`, cx, cy + 2 * scale);
            ctx.restore();
          }

          ctx.restore();
        }
      }

      rafId = requestAnimationFrame(renderFrame);
    };

    rafId = requestAnimationFrame(renderFrame);
    return () => cancelAnimationFrame(rafId);
  }, []);

  const scale = size / BASE_DIAMETER;
  const cssWidth = size + Math.round(24 * scale) * 2;
  const cssHeight = size + Math.round(44 * scale) + Math.round(12 * scale);

  return (
    <div
      className={`${
        fullScreen ? "min-h-screen w-full bg-slate-50" : "w-full py-8"
      } flex flex-col items-center justify-center px-4 select-none ${className}`}
    >
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Fredoka:wght@600;700&display=swap');
      `}</style>

      <div className="flex flex-col items-center justify-center space-y-3">
        <canvas
          ref={canvasRef}
          style={{ width: `${cssWidth}px`, height: `${cssHeight}px` }}
          className="block"
          aria-label={
            isDeterminate
              ? `${label} (${Math.round(clampedTarget)}%)`
              : label
          }
          role="progressbar"
          aria-valuenow={isDeterminate ? Math.round(clampedTarget) : undefined}
          aria-valuemin={0}
          aria-valuemax={100}
        />
        {label && (
          <p className="text-sm font-semibold text-slate-700 text-center">
            {label}
          </p>
        )}
        {sublabel && (
          <p className="text-xs text-slate-500 font-medium text-center">
            {sublabel}
          </p>
        )}
      </div>
    </div>
  );
}

export default LoadingProgress;
