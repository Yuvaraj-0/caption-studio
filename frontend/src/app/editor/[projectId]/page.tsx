"use client";
import "../creator.css";
import { use, useEffect, useMemo, useRef, useState } from "react";
import {
  registry,
  selectStyle,
  type Cue,
  type Span,
  type LanguageMode,
  type CaptionSettings,
  type WordStyle,
  type PresetId,
} from "@shared/types";
import { useDocument, retime } from "@/lib/document";
import { videoStyle } from "@/lib/styles";
import { VideoPreview } from "@/components/VideoPreview";
import { WordEditor } from "@/components/WordEditor";
import { Timeline } from "@/components/Timeline";
import { CreatorPanel, type Tab } from "@/components/CreatorPanel";
import { composition } from "@/lib/composition";
import { ExportPanel } from "@/components/ExportPanel";
import fonts from "@shared/fonts.json";
import type { CustomFont } from "@/components/FontPicker";
import { api } from "@/lib/api";
import { loadFonts } from "@/lib/fonts.mjs";

let fontLoad: Promise<void> | undefined;

export default function Editor({ params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = use(params);
  const { p, edit, history, flush, status, error } = useDocument(projectId);
  const [fontStatus, setFontStatus] = useState("loading");
  const [customFonts, setCustomFonts] = useState<CustomFont[]>([]);
  useEffect(() => {
    let open = true;
    fontLoad ??= loadFonts(fonts);
    async function prepare() {
      const [, library] = await Promise.all([fontLoad, api<CustomFont[]>("fonts")]);
      if (!open) return;
      const loaded = new Set([...document.fonts].map((face) => face.family));
      const results = await Promise.allSettled(
        library.map((face) => (loaded.has(face.family) ? Promise.resolve() : loadFonts([face]))),
      );
      if (!open) return;
      setCustomFonts(library.filter((_, i) => results[i].status === "fulfilled"));
      setFontStatus(results.some((r) => r.status === "rejected") ? "failed" : "ready");
    }
    prepare().catch(() => {
      if (open) setFontStatus("failed");
    });
    return () => {
      open = false;
    };
  }, []);
  const [time, setTime] = useState(0),
    [loop, repeat] = useState<Span>(),
    [hover, audition] = useState<PresetId>(),
    [playing, play] = useState(false);
  const [tab, switchTab] = useState<Tab>("Styles");
  const [scope, setScope] = useState("Video");
  const [selection, select] = useState<{ cue: string; lang: LanguageMode; index: number }>();
  const [muted, mute] = useState(false);
  const [preview, showCaptions] = useState(true);
  const video = useRef<HTMLVideoElement>(null);
  const lang = p?.caption_settings.language_mode ?? "tanglish";
  const plan = useMemo(
    () =>
      p && {
        settings: p.caption_settings,
        cues: p.tracks[lang],
        media: composition(p.media, p.export_settings),
        output: p.export_settings,
        overrides: p.style_overrides,
      },
    [p, lang],
  );
  const previewPlan = useMemo(() => {
    if (!plan || !p || !hover) return plan;
    const settings = { ...plan.settings, ...selectStyle(hover, plan.settings.preset) };
    const patch = videoStyle(p, settings);
    return { ...plan, settings, cues: patch?.tracks?.[lang] ?? plan.cues };
  }, [hover, plan, p, lang]);
  function seek(t: number) {
    if (!video.current) return;
    const at = Math.max(0, Math.min(p?.media.duration ?? Infinity, t));
    video.current.currentTime = at;
    setTime(at);
  }
  function toggle() {
    const el = video.current;
    if (el?.paused) el.play();
    else el?.pause();
  }
  useEffect(() => {
    if (loop && time >= loop.end && playing) seek(loop.start);
  }, [time, loop, playing]);
  useEffect(() => {
    const v = video.current;
    if (!v || !p) return;
    v.onplay = () => play(true);
    v.onpause = () => play(false);
    const press = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.matches("textarea,input,select,button") || e.isComposing) return;
      if (e.code === "Space") {
        e.preventDefault();
        toggle();
      }
      if (e.key === "ArrowLeft" || e.key === "ArrowRight")
        seek(v.currentTime + (e.key === "ArrowLeft" ? -1 : 1) / p.media.fps);
      if ((e.ctrlKey || e.metaKey) && e.key === "z") {
        e.preventDefault();
        history(e.shiftKey);
      }
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [p, history, fontStatus]);
  if (!p || !plan || !previewPlan || fontStatus === "loading")
    return <main className="home">{error || "Preparing your timeline…"}</main>;
  const cues = plan.cues,
    cs = plan.settings;
  const sync = p.analysis.word_sync?.tracks?.[lang];
  const syncedWords = cues.reduce(
    (n, c) => n + (!["estimated", "phrase-only"].includes(c.timing) ? c.tokens.length : 0),
    0,
  );
  const totalWords = cues.reduce((n, c) => n + (c.text.trim().match(/\S+/g)?.length ?? 0), 0);
  const cue =
    cues.find((c) => c.start <= time && time < c.end) ?? cues.find((c) => c.start > time) ?? cues.at(-1);
  const count = cue?.text.match(/\S+/g)?.length || 0;
  const word =
    selection && selection.cue === cue?.id && selection.lang === lang && selection.index < count
      ? selection.index
      : 0;
  function selectWord(index: number, keepFrame = false) {
    if (!cue || index < 0 || index >= count) return;
    video.current?.pause();
    repeat(undefined);
    audition(undefined);
    switchTab("Styles");
    setScope("Word");
    showCaptions(true);
    select({ cue: cue.id, lang, index });
    if (!keepFrame) {
      const token = cue.tokens[index];
      const span = token && !["estimated", "phrase-only"].includes(cue.timing) ? token : cue;
      // Allow a reveal to finish, including the last word of a translated phrase.
      seek(span.start + (span.end - span.start) * (span === cue ? 0.95 : 0.8));
    }
  }
  function commit(next: Cue[]) {
    if (!p) return;
    const tracks = { ...p.tracks, [lang]: next };
    if (lang === p.source_track || lang === "tamil") {
      const before = new Map(cues.map((c) => [c.id, c])),
        after = new Map(next.map((c) => [c.id, c]));
      const changed = new Set(
        [...cues, ...next]
          .filter((c) => {
            const a = before.get(c.id),
              b = after.get(c.id);
            return a?.text !== b?.text || a?.start !== b?.start || a?.end !== b?.end;
          })
          .flatMap((c) => c.refs),
      );
      for (const target of (lang === "tamil" && p.source_track === "english"
        ? ["tanglish"]
        : Object.keys(tracks).filter((k) => k !== lang)) as LanguageMode[]) {
        tracks[target] = tracks[target].map((c) =>
          c.refs.some((id) => changed.has(id))
            ? { ...c, review: [...new Set([...c.review, "Source changed"])] }
            : c,
        );
      }
    }
    edit({ tracks });
  }
  function change(span: Span) {
    if (!cue) return;
    const i = cues.indexOf(cue);
    const start = Math.max(cues[i - 1]?.end || 0, span.start),
      end = Math.min(cues[i + 1]?.start || plan!.media.duration, span.end);
    if (end - start < 0.03) return;
    commit(cues.map((c) => (c === cue ? retime(c, { start, end }) : c)));
    seek(start);
  }
  function apply(patch: WordStyle, scope = "Video", word = 0, range = [0, 0]) {
    if (!p) return;
    const { offsetX, offsetY, ...common } = patch;
    const style = { ...common, language_mode: lang };
    if (scope === "Video") {
      const settings = { ...cs, ...style };
      delete settings.emphasize;
      const update = videoStyle(p, settings, patch);
      if (update) edit(update);
    } else {
      const next = cues.map((c) => {
        if (scope === "Range" ? c.end <= range[0] || c.start >= range[1] : c !== cue) return c;
        if (scope === "Word") {
          if (word >= count) return c;
          const { language_mode, x, margin_pct, ...individual } = patch;
          return {
            ...c,
            wordStyles: { ...c.wordStyles, [word]: { ...c.wordStyles?.[word], ...individual } },
          };
        }
        return { ...c, style: { ...c.style, ...style } };
      });
      edit({ tracks: { ...p.tracks, [lang]: next } });
    }
  }
  return (
    <main className="editor">
      <header>
        <button
          onClick={async () => {
            await flush();
            location.href = "/";
          }}
        >
          ← Projects
        </button>
        <strong>{p.project_name}</strong>
        <small className="engine">{p.analysis.engine || "Legacy"} · Local</small>
        <div className="tools">
          <button onClick={() => history()}>Undo</button>
          <button onClick={() => history(true)}>Redo</button>
          <button className="tag" onClick={() => flush().catch(() => {})}>
            {status}
          </button>
          <button
            className="primary exportJump"
            onClick={() =>
              document.querySelector(".exports")?.scrollIntoView({ behavior: "smooth", block: "center" })
            }
          >
            Export <span aria-hidden="true">↗</span>
          </button>
        </div>
      </header>
      {error && <p className="error">{error}</p>}
      {fontStatus === "failed" && (
        <p className="error">Some caption fonts failed to load. Reload for an accurate preview.</p>
      )}
      <div className="tabs">
        {(["tamil", "tanglish", "english"] as const).map((l) => (
          <button
            key={l}
            className={lang === l ? "active" : ""}
            onClick={() => {
              repeat(undefined);
              edit({ caption_settings: p.styles[l] });
            }}
          >
            {l === "tamil" ? "தமிழ் · Tamil" : l === "tanglish" ? "Tanglish" : "English"}{" "}
            {l === p.source_track
              ? " · Source"
              : l === "english" || p.source_track === "english"
                ? " · Translation"
                : ""}
          </button>
        ))}
        {sync && totalWords > 0 && (
          <small className="tag" title={sync.repaired + " captions realigned automatically during upload"}>
            Word sync · {syncedWords}/{totalWords}
          </small>
        )}
        {p.analysis.reused?.tracks.includes(lang) ? (
          <small className="tag">Saved captions · Exact audio match · {p.analysis.reused.name}</small>
        ) : p.analysis.crosscheck_windows && lang !== "english" ? (
          <small className="tag">Kili · Two passes · {p.analysis.corrections?.length ?? 0} adjustments</small>
        ) : null}
      </div>
      <div className="workspace">
        <div className="panel transcriptPanel">
          <WordEditor
            key={lang}
            time={time}
            p={p}
            lang={lang}
            cues={cues}
            cue={cue}
            word={word}
            selectWord={selectWord}
            seek={seek}
            commit={commit}
            change={change}
            edit={edit}
            flush={flush}
          />
        </div>
        <div className="panel monitor">
          <div className="monitorTop">
            <button className="formatButton" onClick={() => switchTab("Frame")}>
              {p.export_settings?.ratio === "source" || !p.export_settings?.ratio
                ? "Original"
                : p.export_settings.ratio}{" "}
              ▾
            </button>
            <small>
              {plan.media.width} × {plan.media.height}　·　{plan.media.fps.toFixed(2)} fps
            </small>
            <button
              aria-pressed={preview}
              title="Show or hide captions in the preview"
              aria-label="Preview captions"
              onClick={() => showCaptions(!preview)}
            >
              CC
            </button>
          </div>
          <VideoPreview
            preview={preview}
            muted={muted}
            plan={previewPlan}
            audition={
              !playing && hover && cue && registry[hover].category === "Animated"
                ? previewPlan.cues[cues.indexOf(cue)]
                : undefined
            }
            time={time}
            id={projectId}
            video={video}
            setTime={setTime}
            move={apply}
            playing={playing}
            selected={tab === "Styles" && scope === "Word" ? word : undefined}
            selectWord={(index) => selectWord(index, true)}
            moveWord={(index, patch) => apply(patch, "Word", index)}
          />
          <div className="tools transport">
            <button title="Toggle audio" onClick={() => mute(!muted)}>
              {muted ? "Unmute" : "Mute"}
            </button>
            <button onClick={() => seek(time - 1 / p.media.fps)}>−1f</button>
            <button className="primary" onClick={toggle}>
              {playing ? "Pause" : "▶ Play"}
            </button>
            <button onClick={() => seek(time + 1 / p.media.fps)}>+1f</button>
            <button
              className={loop ? "active" : ""}
              onClick={() => {
                if (loop) repeat(undefined);
                else if (cue) {
                  repeat(cue);
                  seek(cue.start);
                  video.current?.play();
                }
              }}
            >
              Loop
            </button>
            <select
              aria-label="Speed"
              defaultValue={1}
              onChange={(e) => {
                video.current!.playbackRate = +e.target.value;
              }}
            >
              {[0.5, 0.75, 1, 1.25, 1.5, 2].map((n) => (
                <option key={n} value={n}>
                  {n}×
                </option>
              ))}
            </select>
          </div>
        </div>
        <div className="panel designPanel">
          <CreatorPanel
            scope={scope}
            setScope={setScope}
            word={word}
            selectWord={selectWord}
            customFonts={customFonts}
            flush={flush}
            tab={tab}
            switchTab={switchTab}
            patchCue={(item) => commit(cues.map((old) => (old.id === item.id ? item : old)))}
            p={p}
            plan={plan}
            cue={cue}
            edit={edit}
            apply={apply}
            audition={audition}
          />
        </div>
      </div>
      <Timeline
        peaks={p.analysis.waveform || []}
        cues={cues}
        selected={cue}
        duration={p.media.duration}
        time={time}
        seek={seek}
        change={change}
      />
      <ExportPanel p={p} flush={flush} />
    </main>
  );
}
