// Use an isolated server with the matching uploads. Arguments are the output
// directory, a mixed-style Tanglish project, and a second timed project.
import { browser } from "./browser.mjs";
import { readFile, writeFile, mkdir } from "node:fs/promises";
import { join } from "node:path";
import assert from "node:assert/strict";

const [root, showcase, backup] = process.argv.slice(2);
const base = process.env.CAPTION_TEST_URL || "http://127.0.0.1:3107";
const registry = JSON.parse(await readFile(new URL("../shared/presets.json", import.meta.url))).presets;
const painter = await readFile(new URL("./src/lib/paint.js", import.meta.url), "utf8");
await mkdir(root, { recursive: true });
const b = await browser();
const page = await b.newPage({ viewport: { width: 1450, height: 970 } });
const btn = (name) => page.getByRole("button", { name, exact: true });
const scope = page.getByLabel("Apply style to");
const all = btn("Apply to entire video");
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const saved = async () => {
  await btn("Saved").waitFor();
  const r = await page.request.get(base + "/api/projects/" + page.url().split("/").pop());
  assert.ok(r.ok());
  return r.json();
};
async function open(document) {
  const r = await page.request.post(base + "/api/projects/import", { data: { document } });
  assert.ok(r.ok(), await r.text());
  const { project_id } = await r.json();
  await page.goto(base + "/editor/" + project_id);
  await page.locator(".tile.chosen").waitFor();
  return saved();
}
async function check(p, preset, lang = "tanglish") {
  assert.equal(p.caption_settings.language_mode, lang);
  assert.equal(p.caption_settings.preset, preset);
  assert.deepEqual(p.styles[lang], p.caption_settings);
  const canvasPage = await b.newPage({ offline: true });
  try {
    await canvasPage.addScriptTag({ content: painter.replaceAll("export function ", "function ") });
    const count = await canvasPage.evaluate(
      ({ plan, registry, preset }) => {
        const canvas = document.createElement("canvas");
        canvas.width = 270;
        canvas.height = 480;
        let samples = 0;
        for (const c of plan.cues) {
          if (!c.text.trim()) continue;
          for (const run of [c, ...c.tokens]) {
            const t = (run.start + run.end) / 2;
            const painted = paint(canvas, plan, t, registry);
            if (painted?.id !== c.id || painted?.preset !== preset)
              throw Error("Unexpected preset for " + c.id + " at " + t + " " + painted?.preset);
            samples++;
          }
        }
        return samples;
      },
      {
        plan: {
          cues: p.tracks[lang],
          settings: p.caption_settings,
          overrides: p.style_overrides,
          media: p.media,
        },
        registry,
        preset,
      },
    );
    assert.ok(count > 0);
    console.log(lang, preset, p.tracks[lang].length, "captions,", count, "sampled cue and word positions");
  } finally {
    await canvasPage.close();
  }
}
const undo = async () => {
  await btn("Undo").click();
  return saved();
};
const clean = (c) => {
  const { style, wordStyles, ignoreSharedStyles, ...rest } = c;
  return rest;
};
try {
  const original = await open(JSON.parse(await readFile(showcase, "utf8")));
  assert.ok(new Set(original.tracks.tanglish.map((c) => c.style.preset)).size > 1);
  await all.click();
  const unified = await saved();
  await check(unified, original.caption_settings.preset);
  assert.deepEqual((await undo()).tracks, original.tracks);
  await btn("Hormozi Pop").click();
  await all.click();
  const chosen = await saved();
  await check(chosen, "hormozi_pop");
  assert.deepEqual(chosen.original, original.original);
  assert.deepEqual(chosen.tracks.tamil, original.tracks.tamil);
  assert.deepEqual(chosen.tracks.english, original.tracks.english);
  assert.deepEqual(chosen.tracks.tanglish.map(clean), original.tracks.tanglish.map(clean));
  for (const [i, c] of chosen.tracks.tanglish.entries()) {
    assert.deepEqual(c.style, {});
    for (const [k, w] of Object.entries(original.tracks.tanglish[i].wordStyles ?? {})) {
      assert.equal(c.wordStyles?.[k]?.emphasize, w.emphasize);
    }
  }
  assert.deepEqual((await undo()).tracks, original.tracks);
  await btn("Redo").click();
  assert.deepEqual((await saved()).tracks, chosen.tracks);
  await page.reload();
  await btn("Hormozi Pop").waitFor();
  assert.deepEqual((await saved()).tracks, chosen.tracks);
  const last = chosen.tracks.tanglish.at(-1).tokens.at(-1);
  await page.locator("video").evaluate((v, t) => (v.currentTime = t), (last.start + last.end) / 2);
  await page.locator(".wordTiming .playing").filter({ hasText: last.text }).waitFor({ state: "attached" });
  await page.screenshot({ path: join(root, "last-cue.jpg") });
  const ids = [chosen.project_id];
  console.log("Video selection, explicit Apply, Undo, Redo, persistence and unchanged timings passed");

  const source = JSON.parse(await readFile(backup, "utf8"));
  const cs = source.tracks.tanglish;
  source.style_overrides.per_segment[cs[1].id] = { preset: "minimal_fade", base_color: "#FFFF00" };
  source.style_overrides.per_word[cs[2].tokens[0].id] = {
    preset: "beast_bounce",
    highlight_color: "#00FFFF",
  };
  cs[0].wordStyles = { 0: { preset: "neon_sign", font_size: 55, emphasize: false } };
  cs.at(-1).style = { preset: "gradient_pop", margin_pct: 0.3, reduceMotion: true };
  const before = await open(source);
  await scope.selectOption("Range");
  const inputs = page.locator(".styles input[type=number]");
  await inputs.nth(0).fill(String(cs[3].start));
  await inputs.nth(1).fill(String(cs[5].end));
  await btn("Box Highlight").click();
  const ranged = await saved();
  assert.deepEqual(
    ranged.tracks.tanglish.filter((c) => c.style.preset === "box_highlight").map((c) => c.id),
    cs.slice(3, 6).map((c) => c.id),
  );
  await all.click();
  await check(await saved(), "box_highlight");
  assert.equal(await scope.inputValue(), "Video");
  assert.deepEqual((await undo()).tracks, ranged.tracks);
  assert.deepEqual((await undo()).tracks, before.tracks);
  for (const [name, key] of [
    ["Cue", "slide_up_mask"],
    ["Word", "karaoke_glow"],
  ]) {
    await scope.selectOption(name);
    await btn(registry[key].label).click();
    const scoped = await saved();
    assert.deepEqual(scoped.tracks.tanglish.slice(1), before.tracks.tanglish.slice(1));
    await all.click();
    const applied = await saved();
    await check(applied, key);
    assert.equal(applied.tracks.tanglish[0].wordStyles[0].emphasize, false);
    assert.deepEqual(applied.tracks.tamil, before.tracks.tamil);
    assert.deepEqual(applied.tracks.english, before.tracks.english);
    assert.deepEqual(applied.style_overrides, before.style_overrides);
    assert.deepEqual((await undo()).tracks, scoped.tracks);
    assert.deepEqual((await undo()).tracks, before.tracks);
  }
  await btn("Templates").click();
  await btn("Apply Violet Bounce").click();
  await check(await saved(), "prism_edge");
  assert.deepEqual((await undo()).tracks, before.tracks);
  await btn("Styles").click();
  for (const lang of ["english", "tamil"]) {
    await page
      .locator(".tabs button")
      .filter({ hasText: lang === "english" ? "English" : "Tamil" })
      .click();
    await btn("Minimal Fade").click();
    const other = await saved();
    await check(other, "minimal_fade", lang);
    assert.deepEqual(other.tracks.tanglish, before.tracks.tanglish);
  }
  await btn("Tanglish").click();
  await btn("Hormozi Pop").click();
  const final = await saved();
  await check(final, "hormozi_pop");
  ids.push(final.project_id);
  await writeFile(join(root, "ids.json"), JSON.stringify(ids));
  assert.deepEqual(errors, []);
  if (process.env.CAPTION_TEST_RENDER) {
    for (const id of ids) {
      await page.goto(base + "/editor/" + id);
      await btn("Captioned MP4").click();
      await page.getByText("Download render ↓").waitFor({ timeout: 240000 });
      console.log("Rendered", id);
    }
  }
} finally {
  await b.close();
}
