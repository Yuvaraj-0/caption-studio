// Usage: node frontend/check-word-frames.mjs project.json captioned.mp4 report.json
// Check every frame of a source-size, source-rate Hormozi Pop export.
// The model timings are the reference here. This measures rendering, not ASR error.
import { readFile, writeFile } from "node:fs/promises";
import { spawn } from "node:child_process";
import { once } from "node:events";
import assert from "node:assert/strict";
import { browser } from "./browser.mjs";
import { installRenderFonts } from "./render-fonts.mjs";

const [file, video, report] = process.argv.slice(2);
const project = JSON.parse(await readFile(file, "utf8"));
const registry = JSON.parse(await readFile(new URL("../shared/presets.json", import.meta.url))).presets;
const { media, caption_settings: settings, style_overrides: overrides } = project;
assert.equal(settings.preset, "hormozi_pop");
assert.equal(settings.highlight_color.toLowerCase(), "#ffe737");
const cues = project.tracks[settings.language_mode];
const rate = media.fps,
  frames = Math.ceil(rate * media.duration - 0.0001);
const instance = await browser();
let samples;
try {
  const page = await instance.newPage({ offline: true });
  await installRenderFonts(page);
  const js = await readFile(new URL("./src/lib/paint.js", import.meta.url), "utf8");
  await page.addScriptTag({ content: js.replaceAll("export function ", "function ") });
  samples = await page.evaluate(
    ({ plan, registry, frames, rate }) => {
      const canvas = document.createElement("canvas");
      canvas.width = plan.media.width;
      canvas.height = plan.media.height;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      const fill = ctx.fillText.bind(ctx);
      const drawn = [];
      ctx.fillText = (text, ...args) => {
        if (ctx.fillStyle === "#ffe737") drawn.push(text);
        fill(text, ...args);
      };
      const checks = [];
      for (let i = 0; i < frames; i++) {
        const t = i / rate;
        const cue = plan.cues.find((c) => c.start <= t && t < c.end);
        const idx = cue?.tokens.findIndex((w) => w.start <= t && t < w.end) ?? -1;
        drawn.length = 0;
        const result = paint(canvas, plan, t, registry);
        if (cue && result?.preset !== plan.settings.preset) throw Error("Wrong preset at frame " + i);
        const size = plan.settings.pageWords || cue?.tokens.length || 1;
        const position = cue?.tokens.findLastIndex((w) => w.start <= t) ?? -1;
        const offset = Math.floor(Math.max(0, position) / size) * size;
        const expected = (cue?.tokens ?? []).flatMap((word, n) =>
          n >= offset && n < offset + size && (n === idx || cue.wordStyles?.[n]?.emphasize)
            ? [word.text.toUpperCase()]
            : [],
        );
        if ((result?.active ?? -1) !== idx || JSON.stringify(drawn) !== JSON.stringify(expected))
          throw Error("Incorrect active word or gap at frame " + i);
        if (idx === -1) {
          checks.push(null);
          continue;
        }
        // Isolate the spoken highlight so a manually marked keyword cannot
        // satisfy the encoded pixel check on behalf of the active word.
        if (expected.length > 1) paint(canvas, { ...plan, cues: [{ ...cue, wordStyles: {} }] }, t, registry);
        const [x, y, w, h] = result.bounds;
        const left = Math.floor(x * canvas.width),
          top = Math.floor(y * canvas.height);
        const area = ctx.getImageData(left, top, Math.ceil(w * canvas.width), Math.ceil(h * canvas.height));
        const points = [];
        for (let j = 0; j < area.data.length; j += 4) {
          const d = area.data;
          if (d[j] > 240 && d[j + 1] > 210 && d[j + 2] < 90 && d[j + 3] > 238)
            points.push([left + ((j / 4) % area.width), top + Math.floor(j / 4 / area.width)]);
        }
        if (!points.length) throw Error("Invisible spoken word at frame " + i);
        checks.push({
          id: cue.id + "-" + idx,
          points: Array.from({ length: 17 }, (_, j) => points[Math.floor((points.length * (j + 0.5)) / 17)]),
        });
      }
      return checks;
    },
    { plan: { media, cues, settings, overrides }, registry, frames, rate },
  );
} finally {
  await instance.close();
}

const points = samples.filter(Boolean).flatMap((r) => r.points);
const top = 2 * Math.floor(Math.min(...points.map((p) => p[1])) / 2);
const bottom = 2 * Math.ceil((Math.max(...points.map((p) => p[1])) + 1) / 2);
const size = media.width * (bottom - top) * 3;
const ff = spawn(
  "ffmpeg",
  [
    "-v",
    "error",
    "-i",
    video,
    "-an",
    "-vf",
    "crop=iw:" + (bottom - top) + ":0:" + top,
    "-fps_mode",
    "passthrough",
    "-f",
    "rawvideo",
    "-pix_fmt",
    "rgb24",
    "pipe:1",
  ],
  { stdio: ["ignore", "pipe", "inherit"] },
);
const complete = once(ff, "close");
let frame = 0,
  offset = 0,
  buffer = Buffer.alloc(size),
  minMatches = 17;
const confirmed = new Map();
try {
  for await (const chunk of ff.stdout) {
    let pos = 0;
    while (pos < chunk.length) {
      const n = Math.min(chunk.length - pos, size - offset);
      chunk.copy(buffer, offset, pos, pos + n);
      offset += n;
      pos += n;
      if (offset !== size) continue;
      const item = samples[frame];
      if (item) {
        const hits = item.points.filter(([x, y]) => {
          const j = ((y - top) * media.width + x) * 3;
          return (
            buffer[j] > 174 &&
            buffer[j + 1] > 151 &&
            buffer[j + 2] < 148 &&
            buffer[j + 1] > buffer[j + 2] + 50
          );
        }).length;
        minMatches = Math.min(minMatches, hits);
        assert.ok(
          hits >= 8,
          "Expected highlighted word " + item.id + " at frame " + frame + " (" + hits + "/17 pixel checks)",
        );
        confirmed.set(item.id, (confirmed.get(item.id) ?? 0) + 1);
      }
      frame++;
      offset = 0;
    }
  }
  assert.equal((await complete)[0], 0);
} finally {
  if (ff.exitCode === null) ff.kill();
}
assert.equal(offset, 0);
assert.equal(frame, frames);
assert.equal(
  confirmed.size,
  cues.reduce((n, c) => n + c.text.trim().split(/\s+/).length, 0),
);
const summary = {
  frames,
  activeFrames: samples.filter(Boolean).length,
  highlightedWords: confirmed.size,
  minimumMatchedPixelsOf17: minMatches,
  shortestHighlightFrames: Math.min(...confirmed.values()),
};
console.log(summary);
await writeFile(
  report,
  JSON.stringify({ ...summary, framesPerWord: Object.fromEntries(confirmed) }, null, 2),
);
