import { useEffect, useRef, useState } from "react";
import type { Cue, Project, Span } from "@shared/types";
import { api, getProject } from "./api";
export const uid = () => crypto.randomUUID();
export const stamp = (n: number) =>
  Math.floor(n / 60)
    .toString()
    .padStart(2, "0") +
  ":" +
  (n % 60).toFixed(2).padStart(5, "0");
export function revise(c: Cue, text: string): Cue {
  const pieces = text.trim().split(/\s+/);
  const same = pieces.length === c.tokens.length;
  return {
    ...c,
    text,
    wordStyles: text.trim().split(/\s+/).length === c.text.trim().split(/\s+/).length ? c.wordStyles : {},
    tokens: same
      ? c.tokens.map((t, i) => (t.text === pieces[i] ? t : { ...t, text: pieces[i], spoken: undefined }))
      : [],
    timing: same ? c.timing : "phrase-only",
    review: [],
    locked: true,
  };
}
export function retime(c: Cue, s: Span): Cue {
  const shift = (n: number) => s.start + ((n - c.start) * (s.end - s.start)) / (c.end - c.start);
  return {
    ...c,
    ...s,
    timing: c.tokens.length ? "manual" : "phrase-only",
    locked: true,
    tokens: c.tokens.map((t) => ({ ...t, start: shift(t.start), end: shift(t.end) })),
  };
}
export function parseSubs(raw: string, source: Cue[], duration: number) {
  const seconds = (v: string) =>
    v
      .replace(",", ".")
      .split(":")
      .reduce((s, n) => s * 60 + Number(n), 0);
  const cues: Cue[] = [];
  for (const chunk of raw.replace(/\r/g, "").split(/\n\s*\n/)) {
    const m = chunk.match(/([\d:.,]+)\s+-->\s+([\d:.,]+).*\n([\s\S]+)/);
    if (!m) continue;
    const start = seconds(m[1]),
      end = seconds(m[2]);
    if (!(start >= (cues.at(-1)?.end || 0) && end > start && end <= duration + 0.001))
      throw Error("Invalid subtitle range");
    cues.push({
      id: uid(),
      start,
      end,
      text: m[3].trim(),
      tokens: [],
      locked: true,
      review: [],
      style: {},
      timing: "phrase-only",
      refs: source.filter((c) => c.end > start && c.start < end).flatMap((c) => c.refs),
    });
  }
  if (!cues.length) throw Error("No valid SRT or WebVTT cues");
  return cues;
}

// One in-flight write, coalesced edits and optimistic revision checking.
export function useDocument(id: string) {
  const [p, set] = useState<Project>(),
    [status, show] = useState("Loading"),
    [error, fail] = useState("");
  const current = useRef<Project | undefined>(undefined),
    saved = useRef<Project | undefined>(undefined);
  const rev = useRef(0),
    writing = useRef<Promise<number> | null>(null),
    timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const past = useRef<Project[]>([]),
    future = useRef<Project[]>([]);
  useEffect(() => {
    let open = true;
    getProject(id)
      .then((v) => {
        if (open) {
          rev.current = v.revision;
          current.current = saved.current = v;
          set(v);
          show("Saved");
        }
      })
      .catch((e) => fail(e.message));
    const guard = (e: BeforeUnloadEvent) => {
      if (current.current !== saved.current) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", guard);
    return () => {
      open = false;
      window.removeEventListener("beforeunload", guard);
    };
  }, [id]);
  function flush(): Promise<number> {
    clearTimeout(timer.current);
    if (writing.current) return writing.current;
    if (!current.current || current.current === saved.current) return Promise.resolve(rev.current);
    show("Saving…");
    fail("");
    writing.current = (async () => {
      while (current.current && current.current !== saved.current) {
        const doc: Project = current.current;
        const {
          tracks,
          styles,
          caption_settings,
          glossary,
          custom_presets,
          favorites,
          style_overrides,
          export_settings,
        } = doc;
        const value = await api<Project>(
          "projects/" + id,
          {
            revision: rev.current,
            export_settings: export_settings ?? {},
            tracks,
            styles,
            caption_settings,
            glossary,
            custom_presets,
            favorites,
            style_overrides,
          },
          "PATCH",
        );
        rev.current = value.revision;
        saved.current = doc;
      }
      show("Saved");
      return rev.current;
    })()
      .catch((e) => {
        show("Retry save");
        fail(e.message);
        throw e;
      })
      .finally(() => {
        writing.current = null;
      });
    return writing.current;
  }
  function update(doc: Project) {
    current.current = doc;
    set(doc);
    show("Editing");
    clearTimeout(timer.current);
    timer.current = setTimeout(() => flush().catch(() => {}), 450);
  }
  function edit(patch: Partial<Project>) {
    past.current.push(current.current!);
    if (past.current.length > 75) past.current.shift();
    future.current = [];
    update({ ...current.current!, ...patch });
  }
  function history(redo = false) {
    const from = redo ? future : past,
      to = redo ? past : future;
    const doc = from.current.pop();
    if (doc) {
      to.current.push(current.current!);
      update(doc);
    }
  }
  return { p, edit, flush, status, error, history };
}
