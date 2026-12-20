"use client";
import { useState } from "react";
import type { Cue, CaptionSettings } from "@shared/types";
import { suggestion } from "@/lib/paint";

type Props = {
  cue: Cue;
  index: number;
  select: (index: number) => void;
  time: number;
  settings: CaptionSettings;
  patch: (cue: Cue) => void;
  seek: (t: number) => void;
};
export function WordTiming({ cue, settings, time, patch, seek, index, select }: Props) {
  const [issue, warn] = useState("");
  const words = cue.text.trim().split(/\s+/);
  if (!cue.text.trim()) return null;
  const timed = cue.tokens.length === words.length && !["estimated", "phrase-only"].includes(cue.timing);
  const t = timed ? cue.tokens[index] : undefined;
  const prev = cue.tokens[index - 1],
    next = cue.tokens[index + 1];
  const hints = settings.autoEmphasis ? suggestion(cue.text).matches : [];
  const isMarked = (n: number) => cue.wordStyles?.[n]?.emphasize ?? hints.includes(n);
  function mark(emphasize?: boolean) {
    patch({ ...cue, wordStyles: { ...cue.wordStyles, [index]: { ...cue.wordStyles?.[index], emphasize } } });
  }
  function adjust(edge: "start" | "end", value: number) {
    if (!t || value === t[edge]) return;
    const start = edge === "start" ? value : t.start;
    const end = edge === "end" ? value : t.end;
    const min = prev?.end ?? cue.start,
      max = next?.start ?? cue.end;
    if (!(start >= min && end <= max && end > start)) {
      warn(
        "Keep the word between " +
          min.toFixed(3) +
          " and " +
          max.toFixed(3) +
          " seconds without crossing its other edge.",
      );
      return;
    }
    warn("");
    patch({
      ...cue,
      timing: "manual",
      locked: true,
      tokens: cue.tokens.map((item, n) => (n === index ? { ...item, start, end } : item)),
    });
    seek(start);
  }
  return (
    <details className="wordTiming">
      <summary>Word timing & emphasis</summary>
      <div className="tools">
        {words.map((word, n) => {
          const token = cue.tokens[n];
          return (
            <button
              key={n}
              aria-pressed={n === index}
              onClick={() => {
                select(n);
                warn("");
              }}
              className={[
                n === index ? "active" : "",
                isMarked(n) ? "marked" : "",
                timed && token && token.start <= time && time < token.end ? "playing" : "",
              ].join(" ")}
            >
              {word}
            </button>
          );
        })}
      </div>
      {t ? (
        <div className="pair">
          {(["start", "end"] as const).map((edge) => (
            <label key={edge}>
              Word {edge}
              <input
                key={index + "-" + t[edge]}
                type="number"
                step=".01"
                defaultValue={+t[edge].toFixed(4)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") e.currentTarget.blur();
                }}
                onBlur={(e) => {
                  const v = e.currentTarget.valueAsNumber;
                  e.currentTarget.value = String(+t[edge].toFixed(4));
                  if (v !== +t[edge].toFixed(4)) adjust(edge, v);
                }}
              />
            </label>
          ))}
        </div>
      ) : (
        <small>This phrase has no word times. You can still style and emphasize each word.</small>
      )}
      {t?.spoken?.length && <small>This word covers the spoken phrase “{t.spoken.join(" ")}”.</small>}
      {issue && <p className="error">{issue}</p>}
      <div className="tools">
        <button
          className={isMarked(index) ? "active" : ""}
          aria-pressed={isMarked(index)}
          onClick={() => mark(!isMarked(index))}
        >
          Emphasize word
        </button>
        <button onClick={() => mark()}>Use default</button>
      </div>
    </details>
  );
}
