"use client";
import { useEffect, useRef, useState, type RefObject } from "react";
import { registry, type Plan, type Cue, type CaptionSettings } from "@shared/types";
import { paint, type PaintedWord } from "@/lib/paint";
import { wordOverride } from "@/lib/styles";
type Position = { offsetX: number; offsetY: number };
function shifted(word: PaintedWord, origin: Position, dx: number, dy: number): Position {
  return {
    offsetX: Math.max(-16384, word.minX, Math.min(16384, word.maxX, origin.offsetX + Math.round(dx))),
    offsetY: Math.max(-16384, word.minY, Math.min(16384, word.maxY, origin.offsetY + Math.round(dy))),
  };
}
type Drag = {
  cue: Cue;
  index: number;
  x: number;
  y: number;
  start: Position;
  position: Position;
};
type Props = {
  plan: Plan;
  audition?: Cue;
  id: string;
  preview: boolean;
  muted: boolean;
  video: RefObject<HTMLVideoElement | null>;
  time: number;
  setTime: (n: number) => void;
  move: (s: Partial<CaptionSettings>) => void;
  playing: boolean;
  selected?: number;
  selectWord: (index: number) => void;
  moveWord: (index: number, position: Position) => void;
};
export function VideoPreview({
  plan,
  id,
  preview,
  muted,
  video,
  time,
  setTime,
  move,
  audition,
  playing,
  selected,
  selectWord,
  moveWord,
}: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [guides, guide] = useState(false),
    [dense, warn] = useState(false);
  const { width, height } = plan.media;
  const [targets, setTargets] = useState<{ id: string; words: PaintedWord[] }>();
  // Canvas hit areas can be one paint behind during rapid key repeats.
  // Always take the offsets from the latest document, never the last frame.
  const targetCue = targets && plan.cues.find((c) => c.id === targets.id && c.start <= time && time < c.end);
  const [drag, setDrag] = useState<Drag>();
  function position(cue: Cue, index: number) {
    const { offsetX = 0, offsetY = 0 } = wordOverride(plan, cue, index);
    return { offsetX, offsetY };
  }
  useEffect(() => {
    const el = video.current!;
    let handle = 0;
    if (!el.requestVideoFrameCallback) return;
    const draw: VideoFrameRequestCallback = (_, info) => {
      setTime(el.paused ? el.currentTime : info.mediaTime);
      handle = el.requestVideoFrameCallback(draw);
    };
    handle = el.requestVideoFrameCallback(draw);
    return () => el.cancelVideoFrameCallback(handle);
  }, [video, setTime]);
  useEffect(() => {
    const el = canvas.current!;
    if (!preview) return;
    if (!audition || plan.settings.reduceMotion || matchMedia("(prefers-reduced-motion: reduce)").matches) {
      // Preview a drag locally. Only releasing the pointer writes an undo entry.
      const drawing =
        drag && !playing
          ? {
              ...plan,
              cues: plan.cues.map((c) =>
                c !== drag.cue
                  ? c
                  : {
                      ...c,
                      wordStyles: {
                        ...c.wordStyles,
                        [drag.index]: { ...c.wordStyles?.[drag.index], ...drag.position },
                      },
                    },
              ),
            }
          : plan;
      const frame = paint(el, drawing, time, registry);
      warn(!!frame?.dense);
      setTargets(!playing && frame ? { id: frame.id, words: frame.words } : undefined);
      return;
    }
    // Loop only the caption canvas. Hovering never seeks the video or modifies the project.
    const start = performance.now();
    const sample = { ...plan, cues: [{ ...audition, style: {} }] };
    const draw = () => {
      const t = ((performance.now() - start) / 1000) % Math.max(0.05, audition.end - audition.start);
      paint(el, sample, audition.start + t, registry);
    };
    draw();
    const handle = setInterval(draw, 33);
    return () => clearInterval(handle);
  }, [plan, time, audition, preview, playing, drag]);
  useEffect(() => setDrag(undefined), [plan, playing, preview, time]);
  return (
    <div className="stage">
      <div
        className="picture"
        style={{
          aspectRatio: width + "/" + height,
          width: "min(100%, calc(var(--preview-height) * " + width / height + "))",
          backgroundColor: plan.output?.background ?? "#0b0e13",
        }}
      >
        <video
          ref={video}
          muted={muted}
          style={{
            objectFit: plan.output?.fit ?? "contain",
            objectPosition:
              (plan.output?.focusX ?? 0.5) * 100 + "% " + (plan.output?.focusY ?? 0.5) * 100 + "%",
          }}
          src={"/api/media/" + id}
          playsInline
          preload="auto"
          onClick={() => {
            const v = video.current!;
            if (v.paused) v.play();
            else v.pause();
          }}
          onSeeked={(e) => setTime(e.currentTarget.currentTime)}
          onTimeUpdate={(e) => {
            if (!("requestVideoFrameCallback" in HTMLVideoElement.prototype))
              setTime(e.currentTarget.currentTime);
          }}
        />
        <canvas ref={canvas} width={width} height={height} hidden={!preview} />
        {preview &&
          !playing &&
          !audition &&
          targetCue &&
          targets &&
          targets.words.map((word) => {
            const { index, text, left, top, width: w, height: h } = word;
            return (
              <button
                key={targetCue.id + "-" + index}
                className="wordTarget"
                aria-label={`Edit word ${index + 1} · ${text}`}
                aria-pressed={selected === index}
                title={`Edit or move “${text}”`}
                style={{
                  left: left * 100 + "%",
                  top: top * 100 + "%",
                  width: w * 100 + "%",
                  height: h * 100 + "%",
                }}
                onClick={(e) => {
                  if (!e.detail) selectWord(index);
                }}
                onKeyDown={(e) => {
                  const dx = Number(e.key === "ArrowRight") - Number(e.key === "ArrowLeft");
                  const dy = Number(e.key === "ArrowDown") - Number(e.key === "ArrowUp");
                  if (!dx && !dy) return;
                  e.preventDefault();
                  selectWord(index);
                  const step = e.shiftKey ? 10 : 1;
                  moveWord(index, shifted(word, position(targetCue, index), dx * step, dy * step));
                }}
                onPointerDown={(e) => {
                  if (e.button !== 0 || !e.isPrimary) return;
                  e.currentTarget.setPointerCapture(e.pointerId);
                  selectWord(index);
                  const start = position(targetCue, index);
                  setDrag({ cue: targetCue, index, x: e.clientX, y: e.clientY, start, position: start });
                }}
                onPointerMove={(e) => {
                  if (!drag || drag.index !== index || !e.currentTarget.hasPointerCapture(e.pointerId))
                    return;
                  const r = e.currentTarget.parentElement!.getBoundingClientRect();
                  const pixels =
                    (plan.media.designEdge || Math.min(width, height)) / Math.min(r.width, r.height);
                  setDrag({
                    ...drag,
                    position: shifted(
                      word,
                      drag.start,
                      (e.clientX - drag.x) * pixels,
                      (e.clientY - drag.y) * pixels,
                    ),
                  });
                }}
                onPointerUp={() => {
                  if (
                    drag &&
                    drag.index === index &&
                    (drag.position.offsetX !== drag.start.offsetX ||
                      drag.position.offsetY !== drag.start.offsetY)
                  )
                    moveWord(index, drag.position);
                  setDrag(undefined);
                }}
                onLostPointerCapture={() => setDrag(undefined)}
                onPointerCancel={() => setDrag(undefined)}
              />
            );
          })}
        {guides && (
          <div
            className="guide"
            style={{
              width: 100 * (plan.settings.safeWidth ?? (width < height ? 0.82 : 0.86)) + "%",
              bottom: 100 * plan.settings.margin_pct + "%",
              left: 100 * (plan.settings.x ?? 0.5) + "%",
            }}
            onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
            onPointerUp={(e) => {
              const r = e.currentTarget.parentElement!.getBoundingClientRect();
              move({
                margin_pct: Math.max(0.035, Math.min(0.78, 1 - (e.clientY - r.top) / r.height)),
                x: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)),
              });
            }}
          >
            <span>Drag to place</span>
          </div>
        )}
      </div>
      <button
        className={guides ? "guides active" : "guides"}
        aria-pressed={guides}
        onClick={() => guide(!guides)}
      >
        Safe guides
      </button>
      {dense && <div className="error">Dense caption · split this phrase</div>}
    </div>
  );
}
