"use client";
import type { CaptionSettings, Cue, Plan, WordStyle } from "@shared/types";
import fonts from "@shared/fonts.json";
import { revise } from "@/lib/document";
import { resetWord, wordOverride } from "@/lib/styles";

const labels: Record<number, string> = {
  100: "Thin",
  200: "Extra light",
  300: "Light",
  400: "Regular",
  500: "Medium",
  600: "Semi bold",
  700: "Bold",
  800: "Extra bold",
  900: "Black",
};

type Selection = {
  cue: Cue;
  word: number;
  patchCue: (cue: Cue) => void;
};

export function WordSelector({ cue, word, patchCue, select }: Selection & { select: (n: number) => void }) {
  const words = cue.text.trim().split(/\s+/);
  return (
    <div className="wordSelect">
      <span>
        Word {word + 1} of {words.length}
      </span>
      <span>Edit text</span>
      <button aria-label="Previous word" disabled={!word} onClick={() => select(word - 1)}>
        ‹
      </button>
      <select aria-label="Word selection" value={word} onChange={(e) => select(+e.target.value)}>
        {words.map((text, i) => (
          <option key={i} value={i}>
            {i + 1} · {text}
          </option>
        ))}
      </select>
      <button aria-label="Next word" disabled={word === words.length - 1} onClick={() => select(word + 1)}>
        ›
      </button>
      <input
        aria-label="Word text"
        key={JSON.stringify([cue.id, word, words[word]])}
        defaultValue={words[word]}
        title="Edit this word. Use the transcript to split or combine words."
        onKeyDown={endEdit}
        onBlur={(e) => {
          const text = e.target.value.trim();
          if (!text || /\s/.test(text)) {
            e.target.value = words[word];
            return;
          }
          if (text === words[word]) return;
          let i = 0;
          patchCue(
            revise(
              cue,
              cue.text.replace(/\S+/g, (value) => (i++ === word ? text : value)),
            ),
          );
        }}
      />
    </div>
  );
}

function endEdit(e: React.KeyboardEvent<HTMLInputElement>) {
  if (e.nativeEvent.isComposing) return;
  if (e.key === "Escape") e.currentTarget.value = e.currentTarget.defaultValue;
  if (e.key === "Escape" || e.key === "Enter") e.currentTarget.blur();
}

// Commit a typed number as one edit, allowing an intermediate minus sign or blank.
function Pixels({
  name,
  value,
  min,
  max,
  update,
}: {
  name: string;
  value: number;
  min: number;
  max: number;
  update: (n: number) => void;
}) {
  return (
    <input
      key={value}
      type="number"
      aria-label={name}
      min={min}
      max={max}
      defaultValue={value}
      onKeyDown={endEdit}
      onBlur={(e) => {
        const n = e.target.valueAsNumber;
        const next = Number.isFinite(n) ? Math.max(min, Math.min(max, Math.round(n))) : value;
        e.target.value = String(next);
        if (next !== value) update(next);
      }}
    />
  );
}

export function WordControls({
  plan,
  cue,
  word,
  patchCue,
  settings,
  change,
}: Selection & {
  plan: Plan;
  settings: CaptionSettings;
  change: (patch: WordStyle) => void;
}) {
  const custom = wordOverride(plan, cue, word);
  const weight = settings.weight ?? 650;
  const weights = [...new Set(fonts.filter((f) => f.family === settings.font).map((f) => f.weight))];
  const available =
    weights.length > 1 ? weights : weights.length ? [400, 700] : [300, 400, 500, 600, 700, 800, 900];
  const edge = plan.media.designEdge || Math.min(plan.media.width, plan.media.height);
  const minSize = Math.max(1, Math.ceil((edge * 8) / 1080));
  const maxSize = Math.min(2000, Math.round((edge * 320) / 1080));
  const overridden = Object.keys(custom).some((key) => key !== "emphasize");
  return (
    <div className="wordControls">
      <div className="pair">
        <label>
          Weight
          <select
            aria-label="Word weight"
            value={weight}
            onChange={(e) => change({ weight: +e.target.value })}
          >
            {!available.includes(weight) && <option value={weight}>{weight} · Auto</option>}
            {available.map((v) => (
              <option key={v} value={v}>
                {v} · {labels[v]}
              </option>
            ))}
          </select>
        </label>
        <div className="wordStepper">
          <span>Size (px)</span>
          <div className="wordAxis">
            <button
              aria-label="Decrease word size"
              disabled={settings.font_size <= minSize}
              onClick={() => change({ font_size: settings.font_size - 1 })}
            >
              −
            </button>
            <Pixels
              name="Word size"
              min={minSize}
              max={maxSize}
              value={settings.font_size}
              update={(font_size) => change({ font_size })}
            />
            <button
              aria-label="Increase word size"
              disabled={settings.font_size >= maxSize}
              onClick={() => change({ font_size: settings.font_size + 1 })}
            >
              +
            </button>
          </div>
        </div>
      </div>
      <div className="wordControlTitle">
        <span>Position (px)</span>
        <button disabled={!overridden} onClick={() => patchCue(resetWord(plan, cue, word))}>
          Reset word
        </button>
      </div>
      <div className="pair">
        {(["offsetX", "offsetY"] as const).map((key, axis) => {
          const limit = Math.min(
            16384,
            Math.round(
              (edge * (axis ? plan.media.height : plan.media.width)) /
                Math.min(plan.media.width, plan.media.height),
            ),
          );
          const value = custom[key] ?? 0;
          const update = (n: number) => change({ [key]: Math.max(-limit, Math.min(limit, n)) });
          const arrow = (sign: number, name: string, icon: string) => (
            <button
              aria-label={"Move word " + name}
              title={"Move " + name + " 4 px · Shift for 10 px"}
              onClick={(e) => update(value + sign * (e.shiftKey ? 10 : 4))}
            >
              {icon}
            </button>
          );
          return (
            <div key={key} className="wordAxis">
              {axis ? arrow(-1, "up", "↑") : arrow(-1, "left", "←")}
              <Pixels
                name={axis ? "Vertical offset" : "Horizontal offset"}
                value={value}
                min={-limit}
                max={limit}
                update={update}
              />
              {axis ? arrow(1, "down", "↓") : arrow(1, "right", "→")}
            </div>
          );
        })}
      </div>
      <small>Drag a word in the paused preview or use the arrows.</small>
    </div>
  );
}
