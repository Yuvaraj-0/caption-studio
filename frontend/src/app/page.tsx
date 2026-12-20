"use client";
import routes from "@shared/recognition.json";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, useEffect } from "react";
import type { Engine, JobRecord } from "@shared/types";
import { api, uploadMedia, watch } from "@/lib/api";
import { stamp } from "@/lib/document";

type Summary = { project_id: string; project_name: string; duration: number; updated_at: string };
const labels = {
  kili: "Kili · Tamil + English",
  parakeet: "Parakeet TDT v2 · English",
  accurate: "Whisper Large v3 · MLX",
  fast: "Whisper Turbo · MLX",
  flex: "Indic-Transcribe Flex",
  sarvam: "Saaras v4 · cloud",
};
export default function Home() {
  const [projects, list] = useState<Summary[]>([]),
    [available, engines] = useState<Record<string, { ready: boolean }>>({});
  const [mode, choose] = useState<Engine>(routes.mixed.engine as Engine),
    [lang, speak] = useState<keyof typeof routes>("mixed"),
    [enhance, improve] = useState(true),
    [syncWords, setSyncWords] = useState(true),
    [reuse, remember] = useState(true),
    [file, load] = useState<File>(),
    [busy, wait] = useState(false);
  const [job, setJob] = useState<JobRecord>(),
    [error, fail] = useState(""),
    [consent, agree] = useState(false),
    [duration, length] = useState(0);
  const [prompt, setPrompt] = useState(""),
    [cloud, setCloud] = useState(""),
    [index, audio] = useState(0);
  const router = useRouter();
  async function openBackup(backup: File) {
    wait(true);
    fail("");
    try {
      const document = JSON.parse(await backup.text());
      const result = await api<{ project_id: string }>("projects/import", {
        document,
        video_path: file ? (await uploadMedia(file)).path : undefined,
      });
      router.push("/editor/" + result.project_id);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    api<Summary[]>("projects")
      .then(list)
      .catch((e) => fail(e.message));
    api<Record<string, { ready: boolean }>>("engines")
      .then(engines)
      .catch((e) => fail(e.message));
  }, []);
  function pick(f?: File) {
    if (!f) return;
    load(f);
    agree(false);
    setJob(undefined);
    fail("");
    const v = document.createElement("video");
    v.preload = "metadata";
    v.src = URL.createObjectURL(f);
    v.onloadedmetadata = () => {
      length(v.duration);
      URL.revokeObjectURL(v.src);
    };
  }
  async function start(retry = false) {
    if (!file) return;
    wait(true);
    fail("");
    try {
      const j = retry
        ? await api<JobRecord>("jobs/" + job?.id + "/retry", {})
        : await api<JobRecord>("jobs/transcribe", {
            video_path: (await uploadMedia(file)).path,
            project_name: file.name.replace(/\.[^.]*$/, ""),
            mode,
            lang,
            audio_index: index,
            enhance,
            sync_words: syncWords,
            reuse_captions: reuse,
            prompt: ["fast", "accurate"].includes(mode) ? prompt : undefined,
            cloud_consent: mode === "sarvam" && consent,
            cloud_mode: mode === "sarvam" ? cloud : undefined,
            romanized: mode === "flex",
          });
      const done = await watch(j, setJob);
      router.push("/editor/" + done.project_id);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <main className="home">
      <header>
        <b className="brand">◩　Caption Studio</b>
        <span className="tag">●　Local workspace</span>
      </header>
      <section className="intro">
        <p className="eyebrow">TRANSCRIPTION　 /　 NEW PROJECT</p>
        <h1>Make every word count.</h1>
        <p>Edit Tamil, Tanglish and English captions on one timeline.</p>
      </section>
      <section className="setup panel">
        <label
          className="drop"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            pick(e.dataTransfer.files[0]);
          }}
        >
          <input
            type="file"
            hidden
            accept=".mov,.mp4,.m4v,.mkv,.webm"
            onChange={(e) => pick(e.target.files?.[0])}
          />
          <span className="upload">↑</span>
          <strong>{file?.name || "Drop a video or browse"}</strong>
          <small>
            {file
              ? (file.size / 1048576).toFixed(1) + " MB　·　" + stamp(duration)
              : "MOV, MP4, M4V, MKV or WebM"}
          </small>
        </label>
        <div className="stack">
          <label>
            Spoken language
            <select
              value={lang}
              disabled={busy}
              onChange={(e) => {
                const next = e.target.value as keyof typeof routes;
                speak(next);
                choose(routes[next].engine as Engine);
                agree(false);
                setCloud("");
                setJob(undefined);
              }}
            >
              {Object.entries(routes).map(([key, route]) => (
                <option value={key} key={key}>
                  {route.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Speech engine
            <select
              value={mode}
              disabled={busy}
              onChange={(e) => {
                choose(e.target.value as Engine);
                setJob(undefined);
                setCloud("");
                if (e.target.value === "parakeet") speak("en");
                if (e.target.value === "kili" && (lang === "en" || lang === "auto")) speak("mixed");
                agree(false);
              }}
            >
              {Object.entries(labels).map(([k, label]) => (
                <option key={k} value={k} disabled={!available[k]?.ready}>
                  {label}
                  {available[k]?.ready ? "" : " · setup required"}
                </option>
              ))}
            </select>
          </label>
          <details>
            <summary>Audio and recognition options</summary>
            <label>
              <input type="checkbox" checked={syncWords} onChange={(e) => setSyncWords(e.target.checked)} />{" "}
              Sync words automatically
            </label>
            <small>
              Checks Tamil, Tanglish and spoken English before the editor opens. Translations keep phrase
              timing.
            </small>
            <label>
              Audio stream (first is 0)
              <input type="number" min={0} value={index} onChange={(e) => audio(+e.target.value)} />
            </label>
            {["fast", "accurate"].includes(mode) && (
              <input
                placeholder="Names or terminology (optional)"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
              />
            )}
            {["kili", "parakeet"].includes(mode) && (
              <>
                <label>
                  <input type="checkbox" checked={enhance} onChange={(e) => improve(e.target.checked)} />{" "}
                  Improve captions automatically
                </label>
                <label>
                  <input type="checkbox" checked={reuse} onChange={(e) => remember(e.target.checked)} /> Reuse
                  saved captions for identical audio
                </label>
              </>
            )}
          </details>
          {mode === "sarvam" && (
            <>
              <select
                value={cloud}
                onChange={(e) => {
                  setCloud(e.target.value);
                  agree(false);
                }}
              >
                <option value="">Original speech</option>
                <option value="translit">Romanized</option>
                <option value="translate">English translation · phrase timing</option>
              </select>
              <label>
                <input type="checkbox" checked={consent} onChange={(e) => agree(e.target.checked)} /> Send one
                audio pass ({stamp(duration)}) to Sarvam. Provider fees may apply.
              </label>
            </>
          )}
          {["kili", "parakeet"].includes(mode) && (
            <small>
              {mode === "kili"
                ? (lang === "ta" ? "Tamil captions" : "Tanglish captions") +
                  (enhance ? " · Local Kili with extra speech checks" : " · Local Kili")
                : "English captions · Local Parakeet"}
              {reuse && " · Reuse saved edits on an exact audio match"}
              {syncWords && " · Auto word sync"}
            </small>
          )}
          <button
            className="primary"
            disabled={
              busy ||
              !file ||
              !available[mode]?.ready ||
              (mode === "sarvam" && !consent) ||
              (mode === "kili" && lang === "en")
            }
            onClick={() => start()}
          >
            {busy ? "Processing…" : "Generate captions　→"}
          </button>
          <label className="btn" title="Open a copy linked to the original upload or the selected video">
            Open project JSON
            <input
              type="file"
              hidden
              accept=".json"
              disabled={busy}
              onChange={(e) => {
                const backup = e.target.files?.[0];
                if (backup) void openBackup(backup);
                e.target.value = "";
              }}
            />
          </label>
          {job && (
            <>
              <progress value={job.progress} max={1} />
              <span>{job.message}</span>
              {busy ? (
                <button onClick={() => api("jobs/" + job.id + "/cancel", {})}>Cancel</button>
              ) : (
                job.status !== "done" && <button onClick={() => start(true)}>Resume job</button>
              )}
            </>
          )}
          {error && <p className="error">{error}</p>}
        </div>
      </section>
      <h2>
        Recent projects <small>{projects.length}</small>
      </h2>
      {projects
        .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
        .map((p) => (
          <div key={p.project_id} className="project">
            <Link href={"/editor/" + p.project_id}>
              <b>{p.project_name}</b>　 <small>{stamp(p.duration)}</small>
            </Link>
            <button
              onClick={async () => {
                if (confirm("Delete this project, exports and unshared media?")) {
                  await api("projects/" + p.project_id, undefined, "DELETE");
                  list(projects.filter((q) => q !== p));
                }
              }}
            >
              Delete
            </button>
          </div>
        ))}
    </main>
  );
}
