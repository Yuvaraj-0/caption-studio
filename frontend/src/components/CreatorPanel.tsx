"use client";
import { useEffect, useState, useMemo, type ComponentProps } from "react";
import formats from "@shared/formats.json";
import { registry, type CaptionSettings, type Cue, type OutputOptions } from "@shared/types";
import { suggestion } from "@/lib/paint";
import { api } from "@/lib/api";
import { PresetPicker } from "./PresetPicker";
import { videoStyle } from "@/lib/styles";

type Props = ComponentProps<typeof PresetPicker> & {
  flush: () => Promise<number>;
  patchCue: (c: Cue) => void;
  tab: Tab;
  switchTab: (tab: Tab) => void;
};
export type Tab = "Styles" | "Effects" | "Frame" | "Templates";
type Template = { id: string; name: string; settings: Omit<CaptionSettings, "language_mode">; edge: number };
const emojiSet = "🔥 🚀 💡 ✨ 🎯 💰 💯 ❤️ 🤩 😂 🎉 👀 👇 🙌 ✅ ⚡️ 🤖 💻 🎬 💬 ⏰ 🌐 🔗 💼".split(" ");
const colors = ["#FDFDFD", "#C39BFF", "#FF72AF", "#FFAE47", "#FFEA57", "#91F990", "#5DE5E1", "#5B9DFF"];

function Effects({ plan, apply, cue, patchCue }: Props) {
  const cs = plan.settings;
  const set = (patch: Partial<CaptionSettings>) => apply(patch, "Video", 0, []);
  const hints = cue ? suggestion(cue.text) : { emoji: "", matches: [] };
  const icon = cue?.emoji ?? (cs.autoEmoji ? hints.emoji : "");
  const matched = useMemo(() => plan.cues.filter((c) => suggestion(c.text).emoji).length, [plan.cues]);
  return (
    <div className="inspector">
      <h2>Caption effects</h2>
      <div className="field">
        <span>Highlight color</span>
        <div className="swatches">
          {colors.map((color) => (
            <button
              key={color}
              style={{ background: color }}
              aria-label={"Highlight " + color}
              aria-pressed={color === cs.highlight_color}
              onClick={() => set({ highlight_color: color })}
            />
          ))}
          <input
            type="color"
            aria-label="Custom highlight"
            value={cs.highlight_color}
            onChange={(e) => set({ highlight_color: e.target.value })}
          />
        </div>
      </div>
      <div className="pair">
        <label>
          Entrance
          <select
            value={cs.entrance ?? "preset"}
            onChange={(e) => set({ entrance: e.target.value as CaptionSettings["entrance"] })}
          >
            <option value="preset">Style default</option>
            <option value="pop">Pop</option>
            <option value="rise">Slide up</option>
            <option value="fade">Fade</option>
            <option value="bounce">Bounce</option>
          </select>
        </label>
        <label>
          Words on screen
          <select value={cs.pageWords ?? 0} onChange={(e) => set({ pageWords: +e.target.value })}>
            <option value={0}>{cs.preset === "karaoke_glow" ? "Auto · 3–5 per line" : "Full phrase"}</option>
            {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => (
              <option value={n} key={n}>
                {n} {n === 1 ? "word" : "words"}
              </option>
            ))}
          </select>
        </label>
      </div>
      {Boolean(cs.pageWords) && (
        <small>Uses timed words. Untimed captions and reduced motion keep the full phrase.</small>
      )}
      {(
        [
          ["caps", "Uppercase"],
          ["activeColor", "Highlight spoken word"],
          ["autoEmphasis", "Emphasize keywords"],
          ["autoEmoji", "Automatic emojis"],
        ] as const
      ).map(([key, label]) => (
        <label className="switch" key={key}>
          {label}
          <input type="checkbox" checked={!!cs[key]} onChange={(e) => set({ [key]: e.target.checked })} />
        </label>
      ))}
      <small>
        Local keyword matches in {matched} of {plan.cues.length} captions. Text exports keep your transcript
        unchanged.
      </small>
      <div className="sectionTitle">
        <h2>Emoji</h2>
        <small>Selected caption</small>
      </div>
      {cue && (
        <>
          <div className="emojis">
            {emojiSet.map((symbol) => (
              <button
                key={symbol}
                aria-label={"Use " + symbol}
                className={icon === symbol ? "active" : ""}
                onClick={() => patchCue({ ...cue, emoji: symbol })}
              >
                {symbol}
              </button>
            ))}
          </div>
          <div className="tools">
            <button
              className={cue.emoji === undefined ? "active" : ""}
              onClick={() => patchCue({ ...cue, emoji: undefined })}
            >
              Default {cs.autoEmoji && hints.emoji}
            </button>
            <button
              className={cue.emoji === "" ? "active" : ""}
              onClick={() => patchCue({ ...cue, emoji: "" })}
            >
              None
            </button>
            <input
              className="customEmoji"
              aria-label="Paste emoji"
              placeholder="Paste emoji"
              maxLength={16}
              value={icon}
              onChange={(e) => {
                const symbol =
                  Array.from(
                    new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(e.target.value),
                  )[0]?.segment ?? "";
                if (!symbol || /[\p{Extended_Pictographic}\p{Regional_Indicator}]/u.test(symbol))
                  patchCue({ ...cue, emoji: symbol });
              }}
              onFocus={(e) => e.target.select()}
            />
          </div>
        </>
      )}
      <div className="pair">
        <label>
          Emoji motion
          <select
            value={cs.emojiMotion ?? "pop"}
            onChange={(e) => set({ emojiMotion: e.target.value as CaptionSettings["emojiMotion"] })}
          >
            <option value="pop">Pop</option>
            <option value="float">Float</option>
            <option value="swing">Swing</option>
            <option value="still">Still</option>
          </select>
        </label>
        <label>
          Placement
          <select
            value={cs.emojiPosition ?? "above"}
            onChange={(e) => set({ emojiPosition: e.target.value as CaptionSettings["emojiPosition"] })}
          >
            <option value="above">Above text</option>
            <option value="below">Below text</option>
          </select>
        </label>
      </div>
      <label className="slider">
        Icon size
        <input
          type="range"
          min=".5"
          max="2"
          step=".05"
          value={cs.emojiScale ?? 1}
          onChange={(e) => set({ emojiScale: +e.target.value })}
        />
        <small>{Math.round((cs.emojiScale ?? 1) * 100)}%</small>
      </label>
      <label className="switch">
        Reduce motion
        <input
          type="checkbox"
          checked={!!cs.reduceMotion}
          onChange={(e) => set({ reduceMotion: e.target.checked })}
        />
      </label>
    </div>
  );
}

function Frame({ p, plan, edit }: Props) {
  const options = p.export_settings ?? {};
  const { width, height } = plan.media;
  const set = (patch: OutputOptions) => edit({ export_settings: { ...options, ...patch } });
  const ratio = options.ratio ?? "source";
  const fit = options.fit ?? "contain";
  const wider = p.media.width / p.media.height > width / height;
  const horizontal = (fit === "cover") === wider;
  const focus = horizontal ? "focusX" : "focusY";
  return (
    <div className="inspector">
      <div className="sectionTitle">
        <h2>Video format</h2>
        <small>
          {width} × {height}
        </small>
      </div>
      <div className="frames">
        {(Object.keys(formats) as (keyof typeof formats)[]).map((key) => {
          const [x, y] = key === "source" ? [p.media.width, p.media.height] : key.split(":").map(Number);
          return (
            <button key={key} className={key === ratio ? "active" : ""} onClick={() => set({ ratio: key })}>
              <span className="formatIcon">
                <i style={{ width: (22 * x) / Math.max(x, y), height: (22 * y) / Math.max(x, y) }} />
              </span>
              <span>
                {formats[key].label}
                <small>{formats[key].hint}</small>
              </span>
              <b>{key === "source" ? p.media.width + " × " + p.media.height : key}</b>
            </button>
          );
        })}
      </div>
      {ratio !== "source" && (
        <>
          <div className="pair">
            <button className={fit === "contain" ? "active" : ""} onClick={() => set({ fit: "contain" })}>
              Fit entire video
            </button>
            <button className={fit === "cover" ? "active" : ""} onClick={() => set({ fit: "cover" })}>
              Fill and crop
            </button>
          </div>
          {Math.abs(p.media.width / p.media.height - width / height) > 0.001 && (
            <label className="slider">
              {horizontal ? "Horizontal" : "Vertical"}
              <input
                aria-label="Frame position"
                type="range"
                min="0"
                max="1"
                step=".01"
                value={options[focus] ?? 0.5}
                onChange={(e) => set({ [focus]: +e.target.value })}
              />
              <small>{Math.round((options[focus] ?? 0.5) * 100)}%</small>
            </label>
          )}
          {fit === "contain" && (
            <label className="row">
              Canvas color
              <input
                type="color"
                value={options.background ?? "#0b0e13"}
                onChange={(e) => set({ background: e.target.value })}
              />
            </label>
          )}
        </>
      )}
      <div className="pair">
        <label>
          Short edge
          <select value={options.resolution ?? 0} onChange={(e) => set({ resolution: +e.target.value })}>
            <option value={0}>Source size</option>
            <option value={720}>720 px</option>
            <option value={1080}>1080 px</option>
          </select>
        </label>
        <label>
          Frame rate
          <select value={options.fps ?? 0} onChange={(e) => set({ fps: +e.target.value })}>
            <option value={0}>Source</option>
            {[24, 25, 30, 60].map((v) => (
              <option key={v} value={v}>
                {v} fps
              </option>
            ))}
          </select>
        </label>
      </div>
      <small>Applies to the preview and MP4, alpha and matte renders. The original video stays intact.</small>
      <button
        onClick={() =>
          set({
            ratio: "source",
            fit: "contain",
            resolution: 0,
            fps: 0,
            focusX: 0.5,
            focusY: 0.5,
            background: "#0b0e13",
          })
        }
      >
        Reset frame
      </button>
    </div>
  );
}

const looks = [
  { name: "Lemon Pop", preset: "silver_screen", accent: "#FFDF57", entrance: "pop" },
  { name: "Mint Lift", preset: "ion_rail", accent: "#66F1D1", entrance: "rise" },
  { name: "Violet Bounce", preset: "prism_edge", accent: "#CAA6FF", entrance: "bounce" },
] as const;

function Templates({ p, apply, flush, edit }: Props) {
  const [items, update] = useState<Template[]>([]),
    [name, rename] = useState(""),
    [error, show] = useState(""),
    [busy, wait] = useState(false);
  useEffect(() => {
    api<Template[]>("templates")
      .then(update)
      .catch((e) => show(e.message));
  }, []);
  async function save() {
    wait(true);
    show("");
    try {
      const revision = await flush();
      const item = await api<Template>("templates", { project_id: p.project_id, revision, name });
      update((list) => [item, ...list]);
      rename("");
    } catch (e) {
      show((e as Error).message);
    } finally {
      wait(false);
    }
  }
  async function remove(item: Template) {
    if (
      !confirm("Remove “" + item.name + "” from your template library? Existing videos will keep the style.")
    )
      return;
    try {
      await api("templates/" + item.id, undefined, "DELETE");
      update((list) => list.filter((t) => t.id !== item.id));
    } catch (e) {
      show((e as Error).message);
    }
  }
  function applyLook(settings: Template["settings"], edge: number) {
    const size = Math.round((settings.font_size * Math.min(p.media.width, p.media.height)) / edge);
    const style = {
      ...settings,
      font_size: Math.max(1, Math.min(2000, size)),
      language_mode: p.caption_settings.language_mode,
    };
    const update = videoStyle(p, style);
    if (update) edit(update);
  }
  return (
    <div className="inspector">
      <h2>Studio templates</h2>
      <small>Apply a three-word layout, keyword highlights and animated emojis to the current track.</small>
      {looks.map(({ name, preset, accent, entrance }) => (
        <button
          key={name}
          aria-label={"Apply " + name}
          className="templateRow"
          aria-pressed={
            p.caption_settings.preset === preset &&
            p.caption_settings.entrance === entrance &&
            p.caption_settings.highlight_color === accent
          }
          onClick={() =>
            applyLook(
              {
                ...registry[preset],
                preset,
                autoEmoji: true,
                emojiMotion: "float",
                emojiPosition: "below",
                emojiScale: 0.9,
                autoEmphasis: true,
                activeColor: false,
                caps: true,
                pageWords: 3,
                entrance,
                highlight_color: accent,
                font_size: 70,
                weight: 850,
                stroke: 4,
                shadow: 8,
                margin_pct: 0.205,
              },
              1080,
            )
          }
        >
          <span style={{ backgroundColor: "#10121c", fontFamily: registry[preset].font, color: accent }}>
            Aa
          </span>
          <div>
            {name}
            <small>
              {registry[preset].label} · {entrance}
            </small>
          </div>
        </button>
      ))}
      <h2>My templates</h2>
      <small>Save this track’s style, colors and effects for any project on this Mac.</small>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <input
          aria-label="Template name"
          placeholder="Template name"
          value={name}
          maxLength={56}
          onChange={(e) => rename(e.target.value)}
        />
        <button className="primary" disabled={!name.trim() || busy}>
          Save template
        </button>
      </form>
      {error && <div className="error">{error}</div>}
      {items.map((item) => (
        <div className="row" key={item.id}>
          <button
            className="templateRow"
            aria-label={"Apply " + item.name}
            onClick={() => applyLook(item.settings, item.edge)}
          >
            <span
              style={{
                fontFamily: item.settings.font,
                backgroundColor: item.settings.background,
                color: item.settings.highlight_color,
              }}
            >
              Aa
            </span>
            <div>
              {item.name}
              <small>
                {registry[item.settings.preset].label} · {item.settings.font}
              </small>
            </div>
          </button>
          <button aria-label={"Remove " + item.name} onClick={() => remove(item)}>
            ×
          </button>
        </div>
      ))}
      {!items.length && <small>Your saved templates will appear here.</small>}
      {p.custom_presets.length > 0 && (
        <>
          <h2>This project</h2>
          {p.custom_presets.map((item, i) => (
            <button key={i} onClick={() => apply(item.settings, "Video", 0, [])}>
              {item.name}
            </button>
          ))}
        </>
      )}
    </div>
  );
}

export function CreatorPanel(props: Props) {
  const { tab, switchTab } = props;
  return (
    <>
      <div className="inspectorTabs">
        {(["Styles", "Effects", "Frame", "Templates"] as const).map((label) => (
          <button key={label} aria-pressed={tab === label} onClick={() => switchTab(label)}>
            {label}
          </button>
        ))}
      </div>
      <div className="inspectorBody">
        <div hidden={tab !== "Styles"}>
          <PresetPicker {...props} />
        </div>
        {tab === "Effects" && <Effects {...props} />}
        {tab === "Frame" && <Frame {...props} />}
        {tab === "Templates" && <Templates {...props} />}
      </div>
    </>
  );
}
