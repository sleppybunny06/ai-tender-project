"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui";

const INK = "#1b2f7a"; // blue-black, like a signing pen
const HEIGHT = 180;

type Point = { x: number; y: number; t: number };

/** The drawing, cropped to the ink with a small margin, as a transparent PNG (null when nothing was drawn). */
export function trimmedPng(canvas: HTMLCanvasElement): Promise<Blob | null> {
  const ctx = canvas.getContext("2d");
  if (!ctx) return Promise.resolve(null);
  const { width, height } = canvas;
  const data = ctx.getImageData(0, 0, width, height).data;
  let top = height, left = width, right = -1, bottom = -1;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      if (data[(y * width + x) * 4 + 3] > 8) {
        if (x < left) left = x;
        if (x > right) right = x;
        if (y < top) top = y;
        if (y > bottom) bottom = y;
      }
    }
  }
  if (right < 0) return Promise.resolve(null);
  const pad = Math.round(Math.max(width, height) * 0.02);
  left = Math.max(0, left - pad);
  top = Math.max(0, top - pad);
  right = Math.min(width - 1, right + pad);
  bottom = Math.min(height - 1, bottom + pad);
  const out = document.createElement("canvas");
  out.width = right - left + 1;
  out.height = bottom - top + 1;
  out.getContext("2d")?.drawImage(canvas, left, top, out.width, out.height, 0, 0, out.width, out.height);
  return new Promise((resolve) => out.toBlob((b) => resolve(b), "image/png"));
}

/**
 * Sign with a finger, pen or mouse. The stroke thins as the pen moves faster, so it reads like ink rather than a
 * drawn line. "Use this signature" hands back a cropped transparent PNG.
 */
export function SignaturePad({ label, busy, onSave, onCancel }: { label: string; busy: boolean; onSave: (png: Blob) => void; onCancel: () => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const last = useRef<Point | null>(null);
  const width = useRef(2.4);
  const [empty, setEmpty] = useState(true);

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const ratio = Math.max(1, Math.min(3, window.devicePixelRatio || 1));
    const box = c.getBoundingClientRect();
    c.width = Math.round((box.width || 600) * ratio);
    c.height = Math.round(HEIGHT * ratio);
    const ctx = c.getContext("2d");
    if (!ctx) return;
    ctx.scale(ratio, ratio);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.strokeStyle = INK;
    ctx.fillStyle = INK;
  }, []);

  const point = (e: React.PointerEvent<HTMLCanvasElement>): Point => {
    const box = e.currentTarget.getBoundingClientRect();
    return { x: e.clientX - box.left, y: e.clientY - box.top, t: e.timeStamp };
  };

  function down(e: React.PointerEvent<HTMLCanvasElement>) {
    e.preventDefault();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    const p = point(e);
    last.current = p;
    width.current = 2.4;
    const ctx = e.currentTarget.getContext("2d");
    ctx?.beginPath();
    ctx?.arc(p.x, p.y, 1.1, 0, Math.PI * 2);
    ctx?.fill();
    setEmpty(false);
  }

  function move(e: React.PointerEvent<HTMLCanvasElement>) {
    const from = last.current;
    if (!from) return;
    const ctx = e.currentTarget.getContext("2d");
    if (!ctx) return;
    const to = point(e);
    const speed = Math.hypot(to.x - from.x, to.y - from.y) / Math.max(1, to.t - from.t); // px per ms
    const target = Math.max(1.1, Math.min(3.2, 3.4 - speed * 1.6));
    width.current += (target - width.current) * 0.35;
    const pressure = e.pointerType === "pen" && e.pressure > 0 ? 0.6 + e.pressure * 0.8 : 1;
    ctx.lineWidth = width.current * pressure;
    ctx.beginPath();
    ctx.moveTo(from.x, from.y);
    const mid = { x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 };
    ctx.quadraticCurveTo(from.x, from.y, mid.x, mid.y);
    ctx.lineTo(to.x, to.y);
    ctx.stroke();
    last.current = to;
  }

  const up = () => {
    last.current = null;
  };

  function clear() {
    const c = canvas.current;
    c?.getContext("2d")?.clearRect(0, 0, c.width, c.height);
    setEmpty(true);
  }

  async function save() {
    if (!canvas.current) return;
    const png = await trimmedPng(canvas.current);
    if (png) onSave(png);
  }

  return (
    <div className="rounded-lg border border-line bg-surface p-3">
      <div className="relative">
        <canvas
          ref={canvas}
          aria-label={label}
          role="img"
          className="block w-full touch-none cursor-crosshair rounded-md bg-white"
          style={{ height: HEIGHT, boxShadow: "inset 0 0 0 1px var(--color-line)" }}
          onPointerDown={down}
          onPointerMove={move}
          onPointerUp={up}
          onPointerCancel={up}
          onPointerLeave={up}
        />
        <div aria-hidden className="pointer-events-none absolute inset-x-6 bottom-10 border-b border-dashed border-line-strong" />
        {empty && (
          <p aria-hidden className="pointer-events-none absolute inset-x-0 bottom-3 text-center text-[12px] text-ink-3">
            Sign above the line
          </p>
        )}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" onClick={save} disabled={busy || empty}>
          {busy ? "Saving…" : "Use this signature"}
        </Button>
        <Button size="sm" variant="secondary" onClick={clear} disabled={busy || empty}>
          Clear
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
