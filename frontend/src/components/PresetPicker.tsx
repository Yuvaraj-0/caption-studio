"use client";
import { useRef, useEffect, useState } from "react";
import {
  registry,
  selectStyle,
  type CaptionSettings,
  type Cue,
  type Plan,
  type PresetId,
  type Project,
  type WordStyle,
} from "@shared/types";
import { paint } from "@/lib/paint";
import { resetWord, selectedStyle } from "@/lib/styles";
import { WordControls, WordSelector } from "./WordControls";
import { FontPicker, type CustomFont } from "./FontPicker";

const names = (Object.keys(registry) as PresetId[]).sort(
  (a, b) => Number(registry[b].category === "Animated") - Number(registry[a].category === "Animated"),
);
const samples = { tamil: "இன்று ஒரு யோசனை", tanglish: "Oru super idea", english: "One great idea" };

function Tile({ plan, cue, name }: { plan: Plan; cue?: Cue; name: PresetId }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const el = canvas.current!;
    const animated = registry[name].category === "Animated";
    const text = samples[plan.settings.language_mode];
    const sample: Cue | undefined = animated
      ? {
          id: "sample",
          text,
          start: 0,
          end: 1.68,
          timing: "manual" as const,
          style: {},
          locked: false,
          refs: [],
          review: [],
          emoji: "",
          wordStyles: { 1: { emphasize: name === "shake_glitch" } },
          tokens: text
            .split(" ")
            .map((text, i) => ({ text, id: "sample-" + i, start: i * 0.56, end: (i + 1) * 0.56 })),
        }
      : cue && { ...cue, style: {}, wordStyles: {} };
    const p = {
      ...plan,
      settings: {
        ...plan.settings,
        ...selectStyle(name, plan.settings.preset),
        ...(animated ? { pageWords: 0, x: 0.5, leading: 1.55, safeWidth: 0.95 } : {}),
        font_size: animated ? 72 : 42,
        margin_pct: animated ? 0.29 : 0.22,
      },
      media: { ...plan.media, width: 760, height: 340, designEdge: 340, thumbnail: animated },
      cues: sample ? [sample] : [],
      overrides: {},
    };
    let timer: ReturnType<typeof setInterval>;
    let start = 0;
    const render = () =>
      paint(
        el,
        p,
        sample ? sample.start + (((performance.now() - start) / 1000) % (sample.end - sample.start)) : 0,
        registry,
      );
    const first = sample?.tokens[0] ?? sample;
    const still = () =>
      paint(
        el,
        p,
        animated
          ? name === "typewriter_reveal" || name === "slide_up_mask"
            ? 1.34
            : 0.64
          : first
            ? first.start + Math.min(0.13, (first.end - first.start) * 0.65)
            : 0,
        registry,
      );
    still();
    const enter = () => {
        clearInterval(timer);
        if (plan.settings.reduceMotion || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
        start = performance.now();
        timer = setInterval(render, 33);
      },
      leave = () => {
        clearInterval(timer);
        still();
      };
    const button = el.parentElement!;
    button.addEventListener("mouseenter", enter);
    button.addEventListener("mouseleave", leave);
    return () => {
      clearInterval(timer);
      button.removeEventListener("mouseenter", enter);
      button.removeEventListener("mouseleave", leave);
    };
  }, [plan, cue, name]);
  return <canvas ref={canvas} width={380} height={170} />;
}

type Props = {
  p: Project;
  customFonts: CustomFont[];
  plan: Plan;
  cue?: Cue;
  scope: string;
  setScope: (scope: string) => void;
  word: number;
  selectWord: (index: number) => void;
  patchCue: (cue: Cue) => void;
  apply: (s: WordStyle, scope: string, word: number, range: number[]) => void;
  edit: (patch: Partial<Project>) => void;
  audition: (name?: PresetId) => void;
};
export function PresetPicker({
  p,
  plan,
  cue,
  apply,
  edit,
  audition,
  customFonts,
  scope,
  setScope,
  word,
  selectWord,
  patchCue,
}: Props) {
  const [q, search] = useState(""),
    [group, filter] = useState("All");
  const [range, select] = useState([0, p.media.duration]),
    [copy, save] = useState<CaptionSettings>();
  const cs = plan.settings;
  const editing = scope === "Word" && cue?.text.trim() ? cue : undefined;
  const heading = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (editing) heading.current?.closest(".inspectorBody")?.scrollTo(0, 0);
  }, [editing?.id, word]);
  const inRange =
    scope === "Range" ? plan.cues.find((c) => c.end > range[0] && c.start < range[1]) : undefined;
  const s =
    scope === "Video"
      ? cs
      : selectedStyle(plan, scope === "Range" ? inRange : cue, scope === "Word" ? word : undefined);
  const [applied, confirmApply] = useState<CaptionSettings>();
  useEffect(() => {
    if (!applied) return;
    const timer = setTimeout(() => confirmApply(undefined), 2400);
    return () => clearTimeout(timer);
  }, [applied]);
  function change(patch: WordStyle) {
    if (scope === "Video" && patch.preset) confirmApply({ ...cs, ...patch });
    apply(patch, scope, word, range);
  }
  const sliders = [
    ["font_size", "Size", 12, 240, 1],
    ["weight", "Weight", 300, 900, 50],
    ["leading", "Leading", 1.4, 2.2, 0.05],
    ["margin_pct", "Bottom", 0.035, 0.8, 0.005],
    ["safeWidth", "Width", 0.45, 0.94, 0.01],
    ["stroke", "Stroke", 0, 12, 0.5],
    ["shadow", "Shadow", 0, 25, 1],
    ["opacity", "Opacity", 0, 1, 0.05],
    ["radius", "Radius", 0, 80, 1],
    ["speed", "Speed", 0.25, 3, 0.05],
    ["intensity", "Emphasis", 0, 2, 0.05],
  ] as const;
  return (
    <section className="styles">
      <div className="row" ref={heading}>
        <h2>{editing ? "Word style" : "Caption style"}</h2>
        <div className="tools styleScope">
          <button
            disabled={scope !== "Word" && !cue?.text.trim()}
            onClick={() => (scope === "Word" ? setScope("Video") : selectWord(word))}
          >
            {scope === "Word" ? "Done" : "Edit word"}
          </button>
          <select
            aria-label="Apply style to"
            value={scope}
            onChange={(e) => (e.target.value === "Word" ? selectWord(word) : setScope(e.target.value))}
          >
            {["Video", "Range", "Cue", "Word"].map((x) => (
              <option key={x} disabled={x === "Word" && !cue?.text.trim()}>
                {x}
              </option>
            ))}
          </select>
        </div>
      </div>
      {scope === "Range" && (
        <div className="row">
          {range.map((n, i) => (
            <input
              type="number"
              key={i}
              value={n}
              onChange={(e) => select(range.map((x, j) => (j === i ? +e.target.value : x)))}
            />
          ))}
        </div>
      )}
      {scope === "Word" && !editing && <small>Choose a caption with text to edit a word.</small>}
      {editing && <WordSelector cue={editing} word={word} patchCue={patchCue} select={selectWord} />}
      <FontPicker settings={s} change={change} customFonts={customFonts} />
      {editing && (
        <WordControls
          key={editing.id + "-" + word}
          plan={plan}
          cue={editing}
          word={word}
          patchCue={patchCue}
          settings={s}
          change={change}
        />
      )}
      <div className="row">
        <input placeholder="Find style" value={q} onChange={(e) => search(e.target.value)} />
        <select aria-label="Style category" value={group} onChange={(e) => filter(e.target.value)}>
          {["All", "Animated", "Futuristic", "Elegant", "Aesthetic", "Classic", "Favorites"].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
      </div>
      {s.preset === "shake_glitch" && (
        <small>
          Only emphasized words shake. Select a word in Word timing &amp; emphasis to override keyword
          matching.
        </small>
      )}
      <div className="tiles" key={group}>
        {names
          .filter(
            (k) =>
              (group === "All" ||
                registry[k].category === group ||
                (group === "Favorites" && p.favorites.includes(k))) &&
              registry[k].label.toLowerCase().includes(q.toLowerCase()),
          )
          .map((k) => (
            <div
              key={k}
              className={"tile " + (s.preset === k ? "chosen" : "")}
              onMouseEnter={() => audition(k)}
              onMouseLeave={() => audition()}
            >
              <button
                title={registry[k].description}
                aria-pressed={s.preset === k}
                onClick={() => {
                  audition();
                  change(selectStyle(k, s.preset));
                }}
              >
                {registry[k].category === "Animated" && (
                  <svg
                    aria-hidden="true"
                    className="motionIcon"
                    width="14"
                    height="14"
                    viewBox="0 0 16 16"
                    fill="none"
                  >
                    <path
                      d="M1.5 5.5H4M.5 8H4M1.5 10.5H4M6.5 3.5L14 8L6.5 12.5Z"
                      stroke="currentColor"
                      strokeWidth="1.4"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                )}
                <Tile plan={plan} cue={cue} name={k} />
                {registry[k].label}
              </button>
              <button
                aria-label={"Favorite " + registry[k].label}
                onClick={() =>
                  edit({
                    favorites: p.favorites.includes(k)
                      ? p.favorites.filter((x) => x !== k)
                      : [...p.favorites, k],
                  })
                }
              >
                {p.favorites.includes(k) ? "★" : "☆"}
              </button>
            </div>
          ))}
      </div>
      <button
        className="primary"
        aria-label="Apply to entire video"
        aria-live="polite"
        disabled={scope === "Range" && (!inRange || range[0] >= range[1])}
        onClick={() => {
          audition();
          apply(s, "Video", word, range);
          setScope("Video");
          confirmApply({ ...s });
        }}
      >
        {scope === "Video" && applied?.language_mode === cs.language_mode && applied.preset === cs.preset
          ? `✓ Applied to all ${plan.cues.length} captions`
          : "Apply to entire video"}
      </button>
      <details>
        <summary>Typography and motion</summary>
        {scope !== "Word" && (
          <>
            <div className="row">
              <small>Text position</small>
              <div className="anchors">
                {["Top", "Middle", "Bottom"].flatMap((v, i) =>
                  ["left", "center", "right"].map((h, j) => (
                    <button
                      key={v + h}
                      title={v + " " + h}
                      aria-label={v + " " + h}
                      aria-pressed={
                        Math.abs((s.x ?? 0.5) - [0.15, 0.5, 0.85][j]) < 0.02 &&
                        Math.abs(s.margin_pct - [0.74, 0.43, 0.12][i]) < 0.02
                      }
                      onClick={() => change({ x: [0.15, 0.5, 0.85][j], margin_pct: [0.74, 0.43, 0.12][i] })}
                    />
                  )),
                )}
              </div>
            </div>
            <div className="row">
              <small>Alignment</small>
              <select
                aria-label="Alignment"
                value={s.align || "center"}
                onChange={(e) => change({ align: e.target.value })}
              >
                {["left", "center", "right"].map((a) => (
                  <option key={a}>{a}</option>
                ))}
              </select>
            </div>
          </>
        )}
        <div className="row">
          {(["base_color", "highlight_color", "background"] as const).map((key, i) => (
            <label key={key}>
              {["Text", "Accent", "Panel"][i]}{" "}
              <input
                type="color"
                value={s[key] || "#000000"}
                onChange={(e) => change({ [key]: e.target.value })}
              />
            </label>
          ))}
        </div>
        {sliders
          .filter(
            ([key]) =>
              scope !== "Word" ||
              !["font_size", "weight", "margin_pct", "leading", "safeWidth"].includes(key),
          )
          .map(([key, label, min, max, step]) => (
            <label key={key} className="slider">
              {label}
              <input
                type="range"
                min={min}
                max={max}
                step={step}
                value={
                  s[key] ??
                  ({ leading: 1.55, speed: 1, intensity: 1, safeWidth: 0.82 } as Record<string, number>)[
                    key
                  ] ??
                  0
                }
                onChange={(e) => change({ [key]: +e.target.value })}
              />
              <small>{s[key] ?? "Auto"}</small>
            </label>
          ))}
        <label>
          <input
            type="checkbox"
            checked={!!s.reduceMotion}
            onChange={(e) => change({ reduceMotion: e.target.checked })}
          />{" "}
          Reduce motion
        </label>
      </details>
      <div className="row">
        <button
          onClick={() =>
            editing
              ? patchCue(resetWord(plan, editing, word))
              : change({
                  ...selectStyle(s.preset, s.preset),
                  reduceMotion: false,
                  speed: 1,
                  intensity: 1,
                  shadow: (registry[s.preset] as Partial<CaptionSettings>).shadow ?? 0,
                  x: 0.5,
                  leading: 1.55,
                  font_size: Math.round(Math.min(p.media.width, p.media.height) * 0.061),
                  margin_pct: p.media.width < p.media.height ? 0.18 : 0.08,
                  safeWidth: p.media.width < p.media.height ? 0.82 : 0.86,
                })
          }
        >
          Reset
        </button>
        <button onClick={() => save(s)}>Copy</button>
        <button disabled={!copy} onClick={() => change(copy!)}>
          Paste
        </button>
        <button
          onClick={() => {
            const name = prompt("Preset name");
            if (name) edit({ custom_presets: [...p.custom_presets, { name, settings: s }] });
          }}
        >
          Save style
        </button>
      </div>
      {p.custom_presets.map((entry, i) => (
        <button key={i} onClick={() => change(entry.settings)}>
          {entry.name}
        </button>
      ))}
    </section>
  );
}
