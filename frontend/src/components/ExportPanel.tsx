"use client";
import { useState } from "react";
import type { Project, JobRecord } from "@shared/types";
import { composition } from "@/lib/composition";
import { api, watch } from "@/lib/api";
export function ExportPanel({ p, flush }: { p: Project; flush: () => Promise<number> }) {
  const [msg, message] = useState(""),
    [busy, set] = useState(false),
    [job, update] = useState<JobRecord>(),
    [file, link] = useState(""),
    [mode, choose] = useState("line");
  const frame = composition(p.media, p.export_settings);
  const id = p.project_id,
    track = p.caption_settings.language_mode;
  const [memoryMessage, inform] = useState("");
  async function memory(action: "remember" | "forget") {
    if (
      action === "forget" &&
      !confirm("Forget the saved captions for this recording? Your projects will stay intact.")
    )
      return;
    set(true);
    try {
      const revision = await flush();
      const result = await api<{ tracks: string[] }>("projects/" + id + "/memory", { revision, action });
      inform(
        action === "forget"
          ? "Saved copy removed."
          : "Saved for repeat uploads · " + result.tracks.join(", "),
      );
    } catch (e) {
      inform((e as Error).message);
    } finally {
      set(false);
    }
  }
  async function run(format: string) {
    set(true);
    link("");
    message("");
    update(undefined);
    try {
      const revision = await flush();
      if (["burn", "matte", "alpha_seq"].includes(format)) {
        const j = await watch(
          await api<JobRecord>("jobs/render", { project_id: id, mode: format, track, revision }),
          update,
        );
        link("/api/exports/" + id + "/download/" + j.result?.file);
      } else {
        const r = await fetch("/api/exports/" + id + "/text", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ track, format, revision, fcpxml_mode: mode }),
        });
        if (!r.ok) throw Error((await r.json()).detail);
        const a = document.createElement("a");
        a.href = URL.createObjectURL(await r.blob());
        a.download = [id, track, "r" + revision, format].join(".");
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 30000);
      }
    } catch (e) {
      message((e as Error).message);
    } finally {
      set(false);
    }
  }
  return (
    <section className="panel exports">
      <div className="row">
        <strong>
          Export　/　{track}　
          <small>
            {frame.width} × {frame.height} ·{" "}
            {p.export_settings?.fps ? p.export_settings.fps + " fps" : "Source fps"}
          </small>
        </strong>
        <select aria-label="Resolve title mode" value={mode} onChange={(e) => choose(e.target.value)}>
          <option value="line">Resolve phrases</option>
          <option value="word">Resolve words</option>
        </select>
      </div>
      <div className="tools">
        {Object.entries({
          burn: "Captioned MP4",
          alpha_seq: "Alpha MOV",
          matte: "Matte MOV",
          srt: "SRT",
          vtt: "WebVTT",
          ass: "ASS",
          fcpxml: "FCPXML",
          json: "Project JSON",
        }).map(([fmt, label]) => (
          <button
            key={fmt}
            className={fmt === "burn" ? "primary" : ""}
            disabled={busy}
            onClick={() => run(fmt)}
          >
            {label}
          </button>
        ))}
      </div>
      <small>
        Rendered video includes framing, animation and emojis. SRT and WebVTT keep full phrases. ASS and
        Resolve use source framing and simpler styling. Translations use phrase timing.
      </small>
      {p.analysis.pcm_sha256 && ["kili", "parakeet"].includes(p.analysis.engine ?? "") && (
        <details>
          <summary>Reuse captions on repeat uploads</summary>
          <small>
            Save complete tracks and styling on this Mac. Saving replaces the previous copy for this exact
            recording. The copy stays here if you delete the project.
          </small>
          <div className="tools">
            <button disabled={busy} onClick={() => memory("remember")}>
              Remember captions
            </button>
            <button disabled={busy} onClick={() => memory("forget")}>
              Forget saved copy
            </button>
            <small role="status">{memoryMessage}</small>
          </div>
        </details>
      )}
      {busy && job && (
        <div className="row">
          <progress max={1} value={job.progress} />
          {job.message}
          <button onClick={() => api("jobs/" + job.id + "/cancel", {})}>Cancel</button>
        </div>
      )}
      {msg && <p className="error">{msg}</p>}
      {file && (
        <a className="btn active" download href={file}>
          Download render ↓
        </a>
      )}
    </section>
  );
}
