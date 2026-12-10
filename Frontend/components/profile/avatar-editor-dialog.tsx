"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { FlipHorizontal2, FlipVertical2, RotateCcw, RotateCw, ZoomIn } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";

const PREVIEW = 320; // on-screen square, px
const OUTPUT = 512; // exported square, px

type View = { turns: number; flipH: boolean; flipV: boolean; zoom: number; x: number; y: number };
const INITIAL: View = { turns: 0, flipH: false, flipV: false, zoom: 1, x: 0, y: 0 };

/** Largest pan allowed so the image still covers the whole square. */
function clampPan(img: ImageBitmap, v: View, size: number) {
  const odd = v.turns % 2 === 1;
  const rw = odd ? img.height : img.width;
  const rh = odd ? img.width : img.height;
  const scale = (size / Math.min(rw, rh)) * v.zoom;
  const mx = Math.max(0, (rw * scale - size) / 2);
  const my = Math.max(0, (rh * scale - size) / 2);
  return { x: Math.min(mx, Math.max(-mx, v.x)), y: Math.min(my, Math.max(-my, v.y)), scale };
}

function draw(canvas: HTMLCanvasElement, img: ImageBitmap, v: View, size: number, panScale = 1) {
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const { x, y, scale } = clampPan(img, { ...v, x: v.x * panScale, y: v.y * panScale }, size);
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, size, size);
  ctx.translate(size / 2 + x, size / 2 + y);
  ctx.scale(v.flipH ? -1 : 1, v.flipV ? -1 : 1); // flips act on screen axes
  ctx.rotate((v.turns * Math.PI) / 2);
  ctx.scale(scale, scale);
  ctx.drawImage(img, -img.width / 2, -img.height / 2);
}

export function AvatarEditorDialog({
  file,
  onCancel,
  onSave,
  busy,
}: {
  file: File | null;
  onCancel: () => void;
  onSave: (blob: Blob) => void;
  busy?: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [img, setImg] = useState<ImageBitmap | null>(null);
  const [view, setView] = useState<View>(INITIAL);
  const drag = useRef<{ px: number; py: number; x: number; y: number } | null>(null);

  useEffect(() => {
    setView(INITIAL);
    setImg(null);
    if (!file) return;
    let alive = true;
    createImageBitmap(file).then((b) => (alive ? setImg(b) : b.close())).catch(() => alive && onCancel());
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [file]);

  useEffect(() => () => img?.close(), [img]);

  useEffect(() => {
    if (img && canvasRef.current) draw(canvasRef.current, img, view, PREVIEW);
  }, [img, view]);

  // Keep the pan inside bounds after zoom/rotate changes.
  const update = useCallback(
    (patch: Partial<View>) =>
      setView((prev) => {
        const next = { ...prev, ...patch };
        if (!img) return next;
        const { x, y } = clampPan(img, next, PREVIEW);
        return { ...next, x, y };
      }),
    [img],
  );

  const onPointerDown = (e: React.PointerEvent) => {
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    drag.current = { px: e.clientX, py: e.clientY, x: view.x, y: view.y };
  };
  const onPointerMove = (e: React.PointerEvent) => {
    if (!drag.current) return;
    update({ x: drag.current.x + e.clientX - drag.current.px, y: drag.current.y + e.clientY - drag.current.py });
  };
  const endDrag = () => (drag.current = null);

  const save = () => {
    if (!img) return;
    const out = document.createElement("canvas");
    draw(out, img, view, OUTPUT, OUTPUT / PREVIEW);
    out.toBlob((b) => b && onSave(b), "image/jpeg", 0.9);
  };

  const tool = "rounded-full";
  return (
    <Dialog open={!!file} onOpenChange={(o) => !o && !busy && onCancel()}>
      <DialogContent className="max-w-[420px]">
        <DialogHeader>
          <DialogTitle>Edit photo</DialogTitle>
          <DialogDescription>Drag to reposition. The circle shows how it will appear.</DialogDescription>
        </DialogHeader>

        <div className="flex flex-col items-center gap-4">
          <div
            className="relative touch-none select-none overflow-hidden rounded-2xl bg-slate-100"
            style={{ width: PREVIEW, height: PREVIEW, maxWidth: "100%", cursor: img ? "grab" : "default" }}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={endDrag}
            onPointerCancel={endDrag}
          >
            <canvas ref={canvasRef} width={PREVIEW} height={PREVIEW} className="size-full" />
            {/* circular guide: dims everything outside the circle */}
            <div className="pointer-events-none absolute inset-0 rounded-full shadow-[0_0_0_999px_rgba(15,23,42,0.45)] ring-2 ring-white/80" />
          </div>

          <div className="flex items-center gap-2">
            <Button type="button" variant="outline" size="icon" className={tool} aria-label="Rotate left" onClick={() => update({ turns: (view.turns + 3) % 4 })}>
              <RotateCcw className="size-4" />
            </Button>
            <Button type="button" variant="outline" size="icon" className={tool} aria-label="Rotate right" onClick={() => update({ turns: (view.turns + 1) % 4 })}>
              <RotateCw className="size-4" />
            </Button>
            <Button type="button" variant="outline" size="icon" className={tool} aria-label="Flip horizontally" onClick={() => update({ flipH: !view.flipH })}>
              <FlipHorizontal2 className="size-4" />
            </Button>
            <Button type="button" variant="outline" size="icon" className={tool} aria-label="Flip vertically" onClick={() => update({ flipV: !view.flipV })}>
              <FlipVertical2 className="size-4" />
            </Button>
          </div>

          <div className="flex w-full items-center gap-3 px-2">
            <ZoomIn className="size-4 shrink-0 text-slate-500" />
            <Slider min={1} max={3} step={0.01} value={[view.zoom]} onValueChange={([z]) => update({ zoom: z })} aria-label="Zoom" />
          </div>
        </div>

        <DialogFooter className="gap-2 sm:gap-2">
          <Button type="button" variant="ghost" className="rounded-full" disabled={busy} onClick={() => setView(INITIAL)}>
            Reset
          </Button>
          <Button type="button" variant="outline" className="rounded-full" disabled={busy} onClick={onCancel}>
            Cancel
          </Button>
          <Button type="button" className="rounded-full bg-lucid text-white hover:bg-lucid/90" disabled={!img || busy} onClick={save}>
            {busy ? "Saving..." : "Save photo"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
