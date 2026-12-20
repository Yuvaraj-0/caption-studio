/** Run on an isolated server. Imports backups as new copies and exercises cross-project styling. */
import { browser } from "./browser.mjs";
import assert from "node:assert/strict";
import { join } from "node:path";
import { readFile, writeFile } from "node:fs/promises";
const root = process.argv[2],
  base = process.env.CAPTION_TEST_URL || "http://127.0.0.1:3107";
if (!root || process.argv.length < 5)
  throw Error("Pass a temporary folder and at least two edited project JSONs");
const b = await browser();
try {
  const page = await b.newPage({ viewport: { width: 1430, height: 950 } });
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const btn = (name) => page.getByRole("button", { name, exact: true });
  const select = (name) => page.getByLabel(name, { exact: true });
  const saved = async () => {
    await btn("Saved").waitFor({ timeout: 10000 });
  };
  const shot = (name) => page.screenshot({ path: join(root, name + ".jpg") });
  const getDoc = async () =>
    (await page.request.get(base + "/api/projects/" + page.url().split("/").at(-1))).json();
  const created = [];
  const load = async (file) => {
    const document = JSON.parse(await readFile(file, "utf8"));
    const r = await page.request.post(base + "/api/projects/import", { data: { document } });
    assert.ok(r.ok(), await r.text());
    const { project_id } = await r.json();
    await page.goto(base + "/editor/" + project_id);
    await page.locator(".cue").first().waitFor();
    await btn("Tanglish").click();
    await saved();
    return project_id;
  };
  const first = await load(process.argv[3]);
  const before = await getDoc();
  const initial = before.tracks.tanglish[0];
  assert.ok(initial.tokens.length >= 2, "Use a backup with word-level timing in the first cue");
  await shot("styles");
  const categories = select("Style category");
  await categories.selectOption("Animated");
  assert.equal(await page.locator(".tile").count(), 10);
  const faces = JSON.parse(await readFile(new URL("../shared/fonts.json", import.meta.url)));
  assert.equal(
    await page.evaluate(() => [...document.fonts].filter((f) => f.status === "loaded").length),
    faces.length,
  );
  const canvas = page.locator(".picture canvas");
  const pixels = () => canvas.evaluate((c) => c.toDataURL().length);
  await btn("Typewriter Reveal").hover();
  const hoverStart = await pixels();
  await page.waitForTimeout(410);
  assert.notEqual(await pixels(), hoverStart);
  await page.mouse.move(0, 0);
  assert.equal(await page.locator("video").evaluate((v) => v.currentTime), 0);
  assert.equal((await getDoc()).revision, before.revision);
  const { presets } = JSON.parse(await readFile(new URL("../shared/presets.json", import.meta.url)));
  for (const [key, style] of Object.entries(presets).filter(([, s]) => s.category === "Animated")) {
    await btn(style.label).click();
    await saved();
    const current = await getDoc();
    assert.equal(current.caption_settings.preset, key);
    assert.equal(current.caption_settings.font, style.font);
    assert.equal(current.caption_settings.weight, style.weight);
    assert.deepEqual(current.tracks, before.tracks);
    if (key === "box_highlight") await shot("animated");
  }
  await page.reload();
  await page.locator(".tile.chosen").waitFor();
  assert.match(await page.locator(".tile.chosen").innerText(), /Shake \/ Glitch Emphasis/);
  await btn(presets[before.caption_settings.preset].label).click();
  await saved();
  console.log(
    "10 animated presets, pause preview, font loading, persistence and unchanged transcripts passed",
  );
  await btn("Effects").click();
  for (const key of ["Automatic emojis", "Emphasize keywords", "Highlight spoken word", "Uppercase"])
    await select(key).check();
  await page.getByRole("combobox", { name: "Words on screen", exact: true }).selectOption("3");
  await page.getByRole("combobox", { name: "Entrance", exact: true }).selectOption("bounce");
  await page.getByRole("combobox", { name: "Emoji motion", exact: true }).selectOption("float");
  await btn("Use 🚀").click();
  await btn("Highlight #FFEA57").click();
  await page.locator("video").evaluate((v) => {
    v.currentTime = 0.43;
  });
  await saved();
  await shot("effects");
  await page.locator(".wordTiming summary").click();
  await btn("Emphasize word").click();
  const end = select("Word end");
  await end.fill("12");
  await end.blur();
  await page.getByText(/Keep the word between/).waitFor();
  await end.fill("0.2");
  await end.blur();
  await saved();
  const doc = await getDoc();
  assert.equal(doc.tracks.tanglish[0].tokens[0].end, 0.2);
  assert.equal(doc.tracks.tanglish[0].wordStyles[0].emphasize, true);
  assert.equal(doc.tracks.tanglish[0].emoji, "🚀");
  assert.deepEqual(doc.original, before.original);
  assert.equal(doc.tracks.tanglish[0].text, initial.text);
  await btn("Undo").click();
  await saved();
  assert.equal((await getDoc()).tracks.tanglish[0].tokens[0].end, initial.tokens[0].end);
  await btn("Redo").click();
  await saved();
  assert.equal((await getDoc()).tracks.tanglish[0].tokens[0].end, 0.2);
  await page.locator(".wordTiming summary").click();
  await btn("Templates").click();
  await btn("Apply Violet Bounce").click();
  await saved();
  const look = (await getDoc()).caption_settings;
  assert.equal(look.preset, "prism_edge");
  assert.equal(look.emojiPosition, "below");
  await btn("Undo").click();
  await saved();
  const label = "Test design " + Date.now();
  await select("Template name").fill(label);
  await btn("Save template").click();
  await btn("Apply " + label).waitFor();
  await shot("templates");
  await btn("Frame").click();
  await page.locator(".frames button").filter({ hasText: "Square" }).click();
  await btn("Fit entire video").click();
  await page.getByRole("combobox", { name: "Short edge", exact: true }).selectOption("720");
  await page.getByRole("combobox", { name: "Frame rate", exact: true }).selectOption("30");
  await saved();
  await page.reload();
  await page.locator(".cue").first().waitFor();
  const restored = await getDoc();
  assert.equal(restored.caption_settings.pageWords, 3);
  assert.equal(restored.caption_settings.autoEmoji, true);
  assert.equal(restored.export_settings.ratio, "1:1");
  assert.equal(restored.tracks.tanglish[0].emoji, "🚀");
  assert.deepEqual(await page.locator(".picture canvas").evaluate((c) => [c.width, c.height]), [720, 720]);
  await btn("Frame").click();
  await shot("frame");
  await btn("Preview captions").click();
  assert.ok(await page.locator(".picture canvas").isHidden());
  await btn("Preview captions").click();
  assert.ok(await page.locator(".picture canvas").isVisible());
  await page.setViewportSize({ width: 390, height: 844 });
  await btn("Effects").click();
  assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
  await shot("phone");
  await page.setViewportSize({ width: 1430, height: 950 });
  created.push(first);
  for (const [i, file] of process.argv.slice(4).entries()) {
    const id = await load(file);
    await btn("Templates").click();
    await btn("Apply " + label).click();
    await saved();
    const next = await getDoc();
    assert.equal(next.caption_settings.language_mode, "tanglish");
    assert.equal(next.caption_settings.emojiMotion, "float");
    assert.equal(next.caption_settings.autoEmoji, true);
    assert.equal(next.tracks.tanglish[0].emoji, undefined);
    await btn("Frame").click();
    await page
      .locator(".frames button")
      .filter({ hasText: i === 0 ? "Portrait" : "Vertical" })
      .click();
    if (!i) await btn("Fill and crop").click();
    await page.getByRole("combobox", { name: "Short edge", exact: true }).selectOption("720");
    await saved();
    created.push(id);
  }
  page.once("dialog", (d) => d.accept());
  await btn("Templates").click();
  await btn("Remove " + label).click();
  await btn("Apply " + label).waitFor({ state: "detached" });
  assert.deepEqual(errors, []);
  await writeFile(join(root, "copies.json"), JSON.stringify(created));
  console.log("Verified templates, word timing, undo, redo, effects, framing, reload and mobile", created);
  if (process.env.CAPTION_TEST_RENDER) {
    for (const id of created) {
      await page.goto(base + "/editor/" + id);
      await saved();
      await btn("Captioned MP4").click();
      const link = page.getByText("Download render ↓");
      await link.waitFor({ timeout: 180000 });
      console.log("Rendered", id, await link.getAttribute("href"));
    }
  }
} finally {
  await b.close();
}
