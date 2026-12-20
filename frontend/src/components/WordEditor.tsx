"use client";
import { useState, useEffect, useRef } from "react";
import type { Cue, JobRecord, Project, LanguageMode, Span } from "@shared/types";
import { parseSubs, revise, stamp, uid } from "@/lib/document";
import { WordTiming } from "./WordTiming";
import { api, watch } from "@/lib/api";

type Props = {
  p: Project;
  time: number;
  lang: LanguageMode;
  cues: Cue[];
  cue?: Cue;
  word: number;
  selectWord: (index: number) => void;
  seek: (n: number) => void;
  commit: (items: Cue[]) => void;
  change: (s: Span) => void;
  edit: (patch: Partial<Project>) => void;
  flush: () => Promise<number>;
};
type Proposal = { warning?: string; id: string; before: string; after: string; source: string };
export function WordEditor({
  p,
  time,
  lang,
  cues,
  cue,
  word,
  selectWord,
  seek,
  commit,
  change,
  edit,
  flush,
}: Props) {
  const [q, search] = useState(""),
    [replacement, replace] = useState(""),
    [review, check] = useState(false),
    [error, fail] = useState("");
  const [busy, wait] = useState(false),
    [diff, show] = useState<Proposal[]>([]),
    [compose, ime] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const request = useRef(0);
  const [sync, setSync] = useState<JobRecord>();
  const [summary, setSummary] = useState("");
  const current = useRef<Project | null>(p);
  useEffect(() => {
    current.current = p;
    return () => {
      current.current = null;
    };
  }, [p]);
  const canSync =
    p.analysis.mode !== "translate" &&
    (lang === p.source_track || (lang === "tanglish" && p.source_track === "tamil"));
  const missing = canSync
    ? cues.filter((c) => c.text.trim() && ["estimated", "phrase-only"].includes(c.timing)).length
    : 0;
  async function syncWords() {
    wait(true);
    fail("");
    setSummary("");
    try {
      const revision = await flush();
      const job = await api<JobRecord>("jobs/align", { project_id: p.project_id, revision });
      setSync(job);
      const result = (await watch(job, setSync)).result;
      const patches = result?.patches;
      if (!patches) throw Error("No word sync result");
      if (current.current !== p)
        throw Error("The transcript changed during word sync. Run it again to sync the latest edits.");
      const tracks = { ...p.tracks };
      for (const name of ["tamil", "tanglish", "english"] as const) {
        const fixes = patches[name];
        if (!fixes?.length) continue;
        const tokens = new Map(fixes.map((patch) => [patch.id, patch.tokens]));
        tracks[name] = tracks[name].map((c) =>
          tokens.has(c.id)
            ? {
                ...c,
                tokens: tokens.get(c.id)!,
                timing: "aligned" as const,
                review: c.review.filter((r) => r !== "estimated" && r !== "phrase-only"),
              }
            : c,
        );
      }
      if (Object.values(patches).some((items) => items.length)) edit({ tracks });
      const counts = patches.english
        ? `${patches.english.length} English`
        : `${patches.tanglish?.length ?? 0} Tanglish` +
          (patches.tamil ? ` and ${patches.tamil.length} Tamil` : "");
      setSummary(
        `Synced ${counts} captions.` +
          (result?.unresolved
            ? ` Kept ${result.unresolved} at phrase timing because the audio was unclear.`
            : ""),
      );
    } catch (err) {
      fail((err as Error).message);
    } finally {
      setSync(undefined);
      wait(false);
    }
  }
  const index = cue ? cues.indexOf(cue) : -1;
  const filtered = cues.filter(
    (c) => (!review || c.review.length) && c.text.toLowerCase().includes(q.toLowerCase()),
  );
  const reviewCount = cues.filter((c) => c.review.length).length;
  useEffect(() => {
    const el = list.current?.querySelector<HTMLElement>(".chosen");
    if (el && list.current) list.current.scrollTop = el.offsetTop - list.current.clientHeight / 3;
  }, [cue?.id]);
  useEffect(() => {
    request.current++;
    wait(false);
    show([]);
    fail("");
    search("");
    check(false);
  }, [lang]);
  function patch(c: Cue) {
    commit(cues.map((x) => (x.id === c.id ? c : x)));
  }
  function split(c: Cue) {
    const words = c.text.trim().split(/\s+/),
      k = Math.ceil(words.length / 2);
    if (k >= words.length) return;
    const mid = c.tokens[k]?.start ?? (c.start + c.end) / 2;
    const l = {
      ...c,
      wordStyles: Object.fromEntries(Object.entries(c.wordStyles ?? {}).filter(([i]) => +i < k)),
      end: mid,
      text: words.slice(0, k).join(" "),
      tokens: c.tokens.slice(0, k),
      locked: true,
    };
    const r = {
      ...c,
      emoji: undefined,
      wordStyles: Object.fromEntries(
        Object.entries(c.wordStyles ?? {})
          .filter(([i]) => +i >= k)
          .map(([i, v]) => [+i - k, v]),
      ),
      start: mid,
      id: uid(),
      text: words.slice(k).join(" "),
      tokens: c.tokens.slice(k),
      locked: true,
    };
    if (c.refs.length === words.length) {
      l.refs = c.refs.slice(0, k);
      r.refs = c.refs.slice(k);
    }
    commit([...cues.slice(0, index), l, r, ...cues.slice(index + 1)]);
  }
  function merge(c: Cue) {
    const n = cues[index + 1];
    if (!n) return;
    commit([
      ...cues.slice(0, index),
      {
        ...c,
        text: c.text + " " + n.text,
        emoji: c.emoji ?? n.emoji,
        refs: [...new Set([...c.refs, ...n.refs])],
        wordStyles: {
          ...c.wordStyles,
          ...Object.fromEntries(
            Object.entries(n.wordStyles ?? {}).map(([i, v]) => [+i + c.text.trim().split(/\s+/).length, v]),
          ),
        },
        timing: c.tokens.length && n.tokens.length && c.timing === n.timing ? c.timing : "phrase-only",
        end: n.end,
        tokens: c.tokens.length && n.tokens.length ? [...c.tokens, ...n.tokens] : [],
        locked: true,
      },
      ...cues.slice(index + 2),
    ]);
  }
  function insert(start: number, end: number) {
    if (end <= start) {
      fail("Shorten a cue first to create space.");
      return;
    }
    commit(
      [
        ...cues,
        {
          id: uid(),
          start,
          end,
          text: "",
          review: ["Add text"],
          refs: [],
          style: {},
          locked: false,
          timing: "manual" as const,
          tokens: [],
        },
      ].sort((a, b) => a.start - b.start),
    );
    seek(start);
  }
  async function suggest(items: Cue[]) {
    const current = ++request.current;
    try {
      fail("");
      wait(true);
      const revision = await flush();
      const proposed = await api<Proposal[]>("projects/" + p.project_id + "/suggest", {
        track: lang,
        revision,
        ids: items.map((c) => c.id),
      });
      if (current !== request.current) return;
      if (!proposed.length)
        throw Error("No unlocked linked cues. Translate into Tamil before generating Tanglish from English.");
      show(proposed);
    } catch (e) {
      if (current === request.current) fail((e as Error).message);
    } finally {
      if (current === request.current) wait(false);
    }
  }
  return (
    <section className="script">
      <div className="row">
        <h2>
          Transcript <small>{cues.length}</small>
        </h2>
        <button className={review ? "active" : ""} onClick={() => check(!review)}>
          Review · {reviewCount}
        </button>
      </div>
      <div className="row">
        <input placeholder="Search transcript" value={q} onChange={(e) => search(e.target.value)} />
        <label className="btn">
          Import
          <input
            type="file"
            hidden
            accept=".vtt,.srt,.json"
            onChange={async (e) => {
              const f = e.target.files?.[0];
              if (!f) return;
              try {
                const raw = await f.text();
                if (f.name.endsWith(".json")) {
                  const doc = JSON.parse(raw);
                  if (
                    doc.schema_version !== "2.0" ||
                    doc.media.checksum !== p.media.checksum ||
                    doc.project_id !== p.project_id
                  )
                    throw Error("Select a backup of this project");
                  if (confirm("Restore all tracks and styles from this backup?"))
                    edit({
                      tracks: doc.tracks,
                      export_settings: doc.export_settings ?? {},
                      styles: doc.styles,
                      caption_settings: doc.caption_settings,
                      glossary: doc.glossary,
                      favorites: doc.favorites,
                      custom_presets: doc.custom_presets,
                      style_overrides: doc.style_overrides,
                    });
                } else {
                  const parsed = parseSubs(raw, p.tracks[p.source_track], p.media.duration);
                  if (confirm("Replace this track with " + parsed.length + " imported cues?")) commit(parsed);
                }
              } catch (err) {
                fail((err as Error).message);
              }
            }}
          />
        </label>
      </div>
      {missing > 0 && (
        <div className="row">
          <small>{sync?.message || `${missing} without word timing`}</small>
          {sync ? (
            <button onClick={() => api("jobs/" + sync.id + "/cancel", {}).catch((err) => fail(err.message))}>
              Cancel sync
            </button>
          ) : (
            <button
              disabled={busy}
              title="Recover missing word timings from the recording. Preserves text and manual timings."
              onClick={syncWords}
            >
              Sync words
            </button>
          )}
        </div>
      )}
      {missing > 0 && p.analysis.word_sync?.warning && <small>{p.analysis.word_sync.warning}</small>}
      {summary && <small role="status">{summary}</small>}
      {q && (
        <div className="row">
          <input placeholder="Replace with" value={replacement} onChange={(e) => replace(e.target.value)} />
          <button
            onClick={() =>
              show(
                filtered
                  .filter((c) => c.text.includes(q))
                  .map((c) => ({
                    id: c.id,
                    before: c.text,
                    source: "Replace",
                    after: c.text.replaceAll(q, replacement),
                  })),
              )
            }
          >
            Preview
          </button>
        </div>
      )}
      {lang !== p.source_track && (
        <div className="row">
          <button disabled={busy} onClick={() => suggest(filtered)}>
            {busy && !sync ? "Generating…" : lang === "tanglish" ? "Romanize unlocked" : "Translate unlocked"}
          </button>
          <button disabled={!cue || busy || cue.locked} onClick={() => cue && suggest([cue])}>
            Selected only
          </button>
        </div>
      )}
      {!!diff.length && (
        <div className="diff">
          {lang !== "tanglish" && (
            <small>Review names, numbers and meaning before accepting translations.</small>
          )}
          {diff.map((r) => (
            <p key={r.id}>
              <small>{r.source}</small>
              <br />
              <del>{r.before}</del> → {r.warning || r.after}
            </p>
          ))}
          <button
            onClick={() => {
              commit(
                cues.map((c) => {
                  const r = diff.find((r) => r.id === c.id && r.before === c.text);
                  return r && !r.warning && (!c.locked || r.source === "Replace")
                    ? { ...revise(c, r.after), locked: r.source === "Replace" }
                    : c;
                }),
              );
              show([]);
            }}
          >
            Accept changes
          </button>
          <button onClick={() => show([])}>Discard</button>
        </div>
      )}
      {p.analysis.issues
        ?.filter((a) => !cues.some((c) => c.start < a.end && c.end > a.start && c.text.trim()))
        .map((a, i) => (
          <div key={i} className="row">
            <button onClick={() => seek(a.start)}>
              {a.reason} · {stamp(a.start)}–{stamp(a.end)}
            </button>
            <button onClick={() => insert(a.start, a.end)}>Add text</button>
          </div>
        ))}
      {error && <p className="error">{error}</p>}
      <div ref={list} className="cues">
        {filtered.map((c) => (
          <div key={c.id} className={"cue " + (cue?.id === c.id ? "chosen" : "")}>
            <button onClick={() => seek(c.start)}>
              <span className="cueIcon" aria-hidden="true">
                ▶
              </span>{" "}
              {stamp(c.start)} – {stamp(c.end)} {c.emoji}
              {c.locked ? " ◇" : ""}
            </button>
            <textarea
              aria-label={"Cue " + c.id}
              rows={2}
              value={c.text}
              placeholder={c.review.join(", ") || "Type subtitle"}
              onFocus={() => {
                if (cue !== c) seek(c.start);
              }}
              onCompositionStart={() => ime(true)}
              onCompositionEnd={() => ime(false)}
              onChange={(e) => patch(revise(c, e.target.value))}
            />
            {!!c.review.length && <small>{c.review.join(" · ")}</small>}
          </div>
        ))}
      </div>
      {cue && (
        <>
          <div className="row">
            {(["start", "end"] as const).map((k) => (
              <label key={k}>
                {k}
                <input
                  type="number"
                  key={cue.id + cue[k]}
                  step=".01"
                  defaultValue={cue[k].toFixed(3)}
                  onBlur={(e) => {
                    if (+e.target.value !== +cue[k].toFixed(3))
                      change({ start: cue.start, end: cue.end, [k]: +e.target.value });
                  }}
                />
              </label>
            ))}
            <small>{cue.timing}</small>
          </div>
          <div className="tools">
            <button disabled={compose || cue.text.trim().split(/\s+/).length < 2} onClick={() => split(cue)}>
              Split
            </button>
            <button disabled={!cues[index + 1]} onClick={() => merge(cue)}>
              Merge
            </button>
            <button
              onClick={() =>
                insert(cue.end, Math.min(cue.end + 1, cues[index + 1]?.start ?? p.media.duration))
              }
            >
              Insert
            </button>
            <button onClick={() => commit(cues.filter((c) => c !== cue))}>Delete</button>
            <button onClick={() => patch({ ...cue, locked: !cue.locked })}>
              {cue.locked ? "Unlock" : "Lock"}
            </button>
            {!!cue.review.length && <button onClick={() => patch({ ...cue, review: [] })}>Reviewed</button>}
          </div>
          <WordTiming
            key={cue.id}
            index={word}
            select={selectWord}
            cue={cue}
            settings={{ ...p.caption_settings, ...cue.style }}
            time={time}
            patch={patch}
            seek={seek}
          />
          <details>
            <summary>Original speech</summary>
            {p.original.words
              .filter((w) => cue.refs.includes(w.id))
              .map((w) => w.word)
              .join(" ")}
            {!p.analysis.reused?.tracks.includes(lang) &&
              p.analysis.corrections
                ?.filter((change) => change.refs.some((id) => cue.refs.includes(id)))
                .map((change) => (
                  <p key={change.refs.join("-") + change.reason}>
                    <small>{change.reason}</small>　{change.before} → {change.after}
                  </p>
                ))}
          </details>
        </>
      )}
      {!cues.length && (
        <button onClick={() => insert(0, Math.min(2, p.media.duration))}>Add first cue</button>
      )}
      <details>
        <summary>Project glossary</summary>
        <textarea
          key={JSON.stringify(p.glossary)}
          placeholder="Tamil = preferred spelling"
          defaultValue={Object.entries(p.glossary)
            .map(([k, v]) => k + "=" + v)
            .join("\n")}
          onBlur={(e) =>
            edit({
              glossary: Object.fromEntries(
                e.target.value
                  .split("\n")
                  .filter((x) => x.includes("="))
                  .map((x) => x.split("=").map((y) => y.trim())),
              ),
            })
          }
        />
      </details>
    </section>
  );
}
