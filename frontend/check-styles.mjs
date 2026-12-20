import { browser } from "./browser.mjs";
import { installRenderFonts } from "./render-fonts.mjs";
import { writeFile, readFile, mkdir } from "node:fs/promises";
import { createHash } from "node:crypto";
import { join } from "node:path";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";

const root = process.argv[2];
const registry = JSON.parse(await readFile(new URL("../shared/presets.json", import.meta.url))).presets;
const keys = Object.keys(registry);
const animated = keys.filter((key) => registry[key].category === "Animated");
assert.equal(animated.length, 10);
const snippets = {
  tamil: "தமிழ் வாழ்க்கை ஸ்ரீ\nResolve-ல குற்றச்சாட்டு",
  tanglish: "Innaikku naama\n4K-la export pannalaam.",
  english: "Let's export today\nin 4K.",
};
const js = (await readFile(new URL("./src/lib/paint.js", import.meta.url), "utf8")).replaceAll(
  "export function ",
  "function ",
);
const b = await browser();
try {
  const page = await b.newPage({ offline: true });
  await installRenderFonts(page);
  await page.addScriptTag({ content: js });
  await page.evaluate(
    ({ registry }) => {
      const canvas = document.createElement("canvas");
      canvas.width = 360;
      canvas.height = 640;
      for (const [term, expected] of [
        ["பணம்", "💰"],
        ["panam", "💰"],
        ["website-ku", "🌐"],
        ["No match", ""],
      ]) {
        if (suggestion(term).emoji !== expected) throw Error("Keyword match " + term);
      }
      const cue = {
        id: "phrase",
        text: "Try this website now",
        start: 0,
        end: 2,
        timing: "manual",
        style: {},
        tokens: ["Try", "this", "website", "now"].map((text, i) => ({
          id: i,
          text,
          start: i * 0.5,
          end: i * 0.5 + 0.4,
        })),
      };
      const before = JSON.stringify(cue);
      for (const preset of Object.keys(registry)) {
        const settings = {
          preset,
          font_size: 24,
          margin_pct: 0.16,
          autoEmoji: true,
          autoEmphasis: true,
          caps: true,
          emojiMotion: "swing",
          pageWords: 2,
        };
        const render = (t, extra = {}, changes = {}) =>
          paint(
            canvas,
            {
              media: { width: 360, height: 640 },
              settings: { ...settings, ...extra },
              cues: [{ ...cue, ...changes }],
            },
            t,
            registry,
          );
        const first = render(0.95),
          second = render(1.2);
        if (
          first.lines.join(" ") !== "TRY THIS" ||
          first.active !== -1 ||
          second.active !== 2 ||
          second.lines.join(" ") !== "WEBSITE NOW" ||
          second.emoji !== "🌐"
        )
          throw Error(preset + " paging");
        const image = canvas.toDataURL();
        if (render(1.2, {}, { emoji: "" }).emoji !== "" || canvas.toDataURL() === image)
          throw Error(preset + " emoji opt out");
        if (render(1.2, {}, { emoji: "🚀" }).emoji !== "🚀") throw Error(preset + " override");
        const still = render(0.2, { reduceMotion: true });
        const raw = canvas.toDataURL();
        render(1.25, { reduceMotion: true });
        if (canvas.toDataURL() !== raw || still.lines.join(" ") !== "TRY THIS WEBSITE NOW")
          throw Error(preset + " reduced motion");
      }
      if (JSON.stringify(cue) !== before) throw Error("Original text changed");
    },
    { registry },
  );
  console.log("All presets passed keyword, emoji, timed paging and reduced-motion checks");
  const report = [];
  for (const [width, height] of [
    [360, 640],
    [640, 360],
    [360, 360],
    [360, 450],
  ]) {
    const dir = join(root, width + "x" + height);
    await mkdir(dir, { recursive: true });
    const cache = join(
      dir,
      createHash("sha256")
        .update(js + JSON.stringify(registry))
        .digest("hex")
        .slice(0, 12),
    );
    const cues = [];
    for (const [lang, text] of Object.entries(snippets)) {
      for (const preset of width === 360 && height < 640 ? [...keys.slice(0, 3), ...animated] : keys) {
        const n = cues.length,
          parts = text.split(/\s+/);
        cues.push({
          id: lang + "-" + preset,
          text,
          start: n,
          end: n + 0.95,
          timing: "provider",
          style: { ...registry[preset], preset },
          wordStyles: preset === "shake_glitch" ? { 1: { emphasize: true } } : {},
          tokens: parts.map((text, i) => ({
            text,
            start: n + (i < 2 ? i * 0.2 : 0.55 + ((i - 2) * 0.4) / (parts.length - 2)),
            end: n + (i < 2 ? (i + 1) * 0.2 : 0.55 + ((i - 1) * 0.4) / (parts.length - 2)),
          })),
        });
      }
    }
    const plan = {
      settings: { preset: "ion_rail", font_size: 25, margin_pct: width < height ? 0.18 : 0.08 },
      cues,
      media: { width, height },
      frames: cues.length * 6,
      rate: 6,
    };
    await writeFile(join(dir, "plan.json"), JSON.stringify(plan));
    execFileSync(
      process.execPath,
      [
        new URL("./render.mjs", import.meta.url).pathname.replaceAll("%20", " "),
        join(dir, "plan.json"),
        cache,
      ],
      { stdio: ["ignore", "ignore", "pipe"] },
    );
    for (let n = 0; n < cues.length; n += 2) {
      const bytes = await readFile(join(cache, n * 6 + ".pngs"));
      const frames = bytes
        .toString("latin1")
        .split("\x89PNG\r\n\x1a\n")
        .slice(1)
        .map((x) => Buffer.from("\x89PNG\r\n\x1a\n" + x, "latin1").toString("base64"));
      const result = await page.evaluate(
        ({ n, plan, registry, frames }) => {
          const canvas = document.createElement("canvas");
          canvas.width = plan.media.width;
          canvas.height = plan.media.height;
          const ctx = canvas.getContext("2d", { willReadFrequently: true });
          const results = [];
          for (let j = 0; j < frames.length; j++) {
            const t = n + j / 6,
              c = plan.cues[Math.floor(t)],
              frame = paint(canvas, plan, t, registry);
            const expected = c.style.caps ? c.text.toUpperCase() : c.text;
            if (!frame || frame.id !== c.id || frame.lines.join("\n") !== expected)
              throw Error("Track/line mismatch " + c.id);
            if (canvas.toDataURL().split(",")[1] !== frames[j])
              throw Error("Frame mismatch " + c.id + " " + t);
            const { data } = ctx.getImageData(0, 0, canvas.width, canvas.height);
            let pixels = 0;
            for (let k = 3; k < data.length; k += 4)
              if (data[k] > 16) {
                const p = (k - 3) / 4,
                  x = p % canvas.width,
                  y = p / canvas.width;
                if (x < 2 || x >= canvas.width - 2 || y < 2 || y >= canvas.height - 2)
                  throw Error("Clipping " + c.id);
                pixels++;
              }
            const starting = j % 6 === 0;
            const darkStart = starting && ["slide_up_mask", "minimal_fade"].includes(c.style.preset);
            const cursor = starting && c.style.preset === "typewriter_reveal";
            if (pixels < (cursor ? 5 : 50) && !darkStart) throw Error("Empty " + c.id + " at " + t);
            if (j % 6 === 3 && frame.active !== -1) throw Error("Pause " + c.id);
            if (j % 6 === 2) {
              const staticPlan = { ...plan, settings: { ...plan.settings, reduceMotion: true } };
              const fallback = { ...plan, cues: [{ ...c, timing: "phrase-only", tokens: [] }] };
              for (const variant of [staticPlan, fallback]) {
                const a = paint(canvas, variant, t, registry);
                if (!a || a.active !== -1 || a.lines.join("\n") !== expected)
                  throw Error("Phrase timing " + c.id);
                const start = canvas.toDataURL();
                paint(canvas, variant, t + 0.35, registry);
                if (variant === staticPlan && start !== canvas.toDataURL()) throw Error("Motion " + c.id);
                if (paint(canvas, variant, c.end, registry)) throw Error("Exit " + c.id);
              }
              results.push({ id: c.id, dense: frame.dense, frames: 6, reducedMotion: true, phrase: true });
            }
          }
          return results;
        },
        { n, plan, registry, frames },
      );
      report.push(...result.map((r) => ({ ...r, width, height })));
    }
    const pngs = Array.from({ length: Math.ceil(plan.frames / 12) }, (_, i) => join(cache, i * 12 + ".pngs"));
    const data = Buffer.concat(await Promise.all(pngs.map((x) => readFile(x))));
    const ff = (args) =>
      execFileSync(
        "ffmpeg",
        ["-v", "error", "-y", "-f", "image2pipe", "-framerate", "6", "-c:v", "png", "-i", "pipe:0", ...args],
        { input: data },
      );
    const video = join(dir, "samples.mp4");
    ff([
      "-f",
      "lavfi",
      "-i",
      "testsrc2=s=" + width + "x" + height + ":r=6",
      "-filter_complex",
      "[1:v][0:v]overlay=shortest=1",
      "-c:v",
      "libx264",
      "-crf",
      "16",
      "-pix_fmt",
      "yuv420p",
      video,
    ]);
    if (cues.length === keys.length * 3) {
      const landscape = width > height;
      const white = "color=c=0x344155:s=" + width + "x" + height + ":r=6";
      ff([
        "-f",
        "lavfi",
        "-i",
        white,
        "-filter_complex",
        "[1:v][0:v]overlay=shortest=1,select='eq(mod(n,6),2)',crop=" +
          width +
          ":" +
          (landscape ? 160 : 240) +
          ":0:" +
          (landscape ? 200 : 360) +
          ",scale=330:-1,tile=5x9",
        "-fps_mode",
        "vfr",
        join(dir, "sheet-%d.jpg"),
      ]);
    }
    console.log(width, height, cues.length, "passed");
  }
  assert.equal(report.length, 348);
  await writeFile(join(root, "style-results.json"), JSON.stringify(report, null, 2));
} finally {
  await b.close();
}
