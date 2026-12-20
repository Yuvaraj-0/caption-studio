"use client";
import { useRef, useState, useEffect } from "react";
import type { Cue, Span } from "@shared/types";
import { stamp } from "@/lib/document";
type Props = {
  peaks: number[];
  cues: Cue[];
  selected?: Cue;
  duration: number;
  time: number;
  seek: (n: number) => void;
  change: (s: Span) => void;
};
export function Timeline({ peaks, cues, selected, duration, time, seek, change }: Props) {
  const [zoom, setZoom] = useState(1);
  const [drag, setDrag] = useState<Span>();
  const display = drag ?? selected;
  const ticks = Array.from({ length: Math.ceil(10 * zoom) }, (_, i) => (duration * i) / (10 * zoom));
  function move(e: React.PointerEvent, key: "start" | "end") {
    if (!selected || !rail.current) return;
    const bounds = rail.current.getBoundingClientRect(),
      i = cues.indexOf(selected);
    const t = (duration * (e.clientX - bounds.left)) / bounds.width;
    const low = key === "start" ? (cues[i - 1]?.end ?? 0) : selected.start + 0.03;
    const high = key === "end" ? (cues[i + 1]?.start ?? duration) : selected.end - 0.03;
    return { start: selected.start, end: selected.end, [key]: Math.max(low, Math.min(high, t)) };
  }
  const rail = useRef<HTMLDivElement>(null),
    wave = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = wave.current!,
      ctx = c.getContext("2d")!;
    ctx.clearRect(0, 0, c.width, c.height);
    ctx.fillStyle = "#a08bd9";
    peaks.forEach((v, i) =>
      ctx.fillRect((i * c.width) / peaks.length, 26 - 24 * v, (c.width / peaks.length) * 0.8, 48 * v),
    );
  }, [peaks, zoom]);
  useEffect(() => {
    const el = rail.current!,
      box = el.parentElement!,
      x = (el.clientWidth * time) / duration;
    if (x > box.scrollLeft + box.clientWidth || x < box.scrollLeft) box.scrollLeft = x - box.clientWidth / 3;
  }, [time, duration, zoom]);
  const pct = (n: number) => (100 * n) / duration + "%";
  return (
    <section className="timeline">
      <div className="row">
        <h2>Timeline</h2>
        <small>
          {drag ? stamp(drag.start) + " – " + stamp(drag.end) : stamp(time) + " / " + stamp(duration)}
        </small>
        <label>
          Zoom <input type="range" min={1} max={20} value={zoom} onChange={(e) => setZoom(+e.target.value)} />
        </label>
      </div>
      <div className="scroll">
        <div
          className="rail"
          ref={rail}
          style={{ width: 100 * zoom + "%" }}
          onClick={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            seek((duration * (e.clientX - r.left)) / r.width);
          }}
        >
          <div className="ticks">
            {ticks.map((t, i) => (
              <span key={i} style={{ left: pct(t) }}>
                {stamp(t).slice(0, 5)}
              </span>
            ))}
          </div>
          <canvas width={Math.min(8000, zoom * 1400)} height={52} ref={wave} />
          {cues.map((c) => (
            <span
              className={c.id === selected?.id ? "segment current" : "segment"}
              key={c.id}
              title={c.text}
              style={{
                left: pct(c === selected && drag ? drag.start : c.start),
                width: pct(c === selected && drag ? drag.end - drag.start : c.end - c.start),
              }}
            >
              {c.text}
            </span>
          ))}
          <i style={{ left: pct(time) }} />
          {display &&
            (["start", "end"] as const).map((key) => (
              <b
                title={"Drag " + key}
                key={key}
                style={{ left: pct(display[key]) }}
                onClick={(e) => e.stopPropagation()}
                onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
                onPointerMove={(e) => {
                  if (e.currentTarget.hasPointerCapture(e.pointerId)) setDrag(move(e, key));
                }}
                onPointerCancel={() => setDrag(undefined)}
                onPointerUp={(e) => {
                  const span = move(e, key);
                  setDrag(undefined);
                  if (span) change(span);
                }}
              />
            ))}
        </div>
      </div>
    </section>
  );
}
