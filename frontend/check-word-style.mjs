// Run against a disposable local app with the matching uploads. Import a
// three-track backup containing a multiword English translation and timed Tamil.
import assert from "node:assert/strict";
import { readFile, writeFile, mkdir } from "node:fs/promises";
import { join } from "node:path";
import { browser } from "./browser.mjs";

const [root, source] = process.argv.slice(2);
await mkdir(root, { recursive: true });
const base = process.env.CAPTION_TEST_URL || "http://127.0.0.1:3107";
const b = await browser();
const page = await b.newPage({ viewport: { width: 1440, height: 960 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.setDefaultTimeout(12000);
const btn = (name) => page.getByRole("button", { name, exact: true });
const field = (name) => page.getByLabel(name, { exact: true });
const fill = async (name, n) => {
  await field(name).fill(String(n));
  await field(name).press("Enter");
};
const save = async () => {
  await btn("Saved").waitFor();
  const response = await page.request.get(base + "/api/projects/" + page.url().split("/").at(-1));
  assert.ok(response.ok());
  return response.json();
};
const tab = async (lang) => {
  await page.locator(".tabs button").filter({ hasText: lang }).click();
  await btn("Saved").waitFor();
};
try {
  const document = JSON.parse(await readFile(source, "utf8"));
  const r = await page.request.post(base + "/api/projects/import", { data: { document } });
  assert.ok(r.ok(), await r.text());
  const { project_id } = await r.json();
  await page.goto(base + "/editor/" + project_id);
  await tab("English");
  const initial = await save();
  const targets = page.locator(".wordTarget");
  await targets.nth(2).click();
  assert.equal(await field("Apply style to").inputValue(), "Word");
  assert.equal(await field("Word selection").inputValue(), "2");
  const originalWord = initial.tracks.english[0].text.trim().split(/\s+/)[2];
  assert.equal(await field("Word text").inputValue(), originalWord);
  await field("Font").selectOption("Montserrat");
  await field("Word weight").selectOption("800");
  await fill("Word size", 84);
  await btn("Increase word size").click();
  assert.equal(await field("Word size").inputValue(), "85");
  await btn("Decrease word size").click();
  assert.equal(await field("Word size").inputValue(), "84");
  for (const [name, x, y] of [
    ["left", -4, 0],
    ["up", -4, -4],
    ["right", 0, -4],
    ["down", 0, 0],
  ]) {
    await btn("Move word " + name).click();
    assert.equal(await field("Horizontal offset").inputValue(), String(x));
    assert.equal(await field("Vertical offset").inputValue(), String(y));
  }
  await targets.nth(2).press("ArrowRight");
  await targets.nth(2).press("Shift+ArrowUp");
  assert.equal(await field("Horizontal offset").inputValue(), "1");
  assert.equal(await field("Vertical offset").inputValue(), "-10");
  await fill("Horizontal offset", 12);
  await fill("Vertical offset", -18);
  const styled = await save();
  const expected = structuredClone(initial.tracks);
  expected.english[0].wordStyles = {
    ...expected.english[0].wordStyles,
    2: { font: "Montserrat", weight: 800, font_size: 84, offsetX: 12, offsetY: -18 },
  };
  assert.deepEqual(styled.tracks, expected);
  assert.deepEqual(styled.caption_settings, initial.caption_settings);
  const box = await targets.nth(2).boundingBox();
  const x = box.x + box.width / 2,
    y = box.y + box.height / 2;
  const frame = await page.locator(".picture").boundingBox();
  const ratio = document.media.width / frame.width;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 8, y - 19, { steps: 6 });
  await page.mouse.up();
  const dragged = await save();
  const moved = dragged.tracks.english[0].wordStyles[2];
  assert.ok(Math.abs(moved.offsetX - 12 - 8 * ratio) < 2, JSON.stringify(moved));
  assert.ok(Math.abs(moved.offsetY + 18 + 19 * ratio) < 2, JSON.stringify(moved));
  await btn("Undo").click();
  assert.deepEqual((await save()).tracks, styled.tracks);
  await btn("Redo").click();
  assert.deepEqual((await save()).tracks, dragged.tracks);
  await btn("Reset word").click();
  assert.deepEqual((await save()).tracks, initial.tracks);
  await btn("Undo").click();
  await save();
  await page.reload();
  await btn("Edit word").click();
  await field("Word selection").selectOption("2");
  assert.equal(await field("Font").inputValue(), "Montserrat");
  assert.equal(await field("Word size").inputValue(), "84");
  assert.equal(await field("Vertical offset").inputValue(), String(moved.offsetY));
  await page.screenshot({ path: join(root, "word-editor.jpg") });
  await btn("Next word").click();
  assert.equal(await field("Word selection").inputValue(), "3");
  assert.equal(await field("Font").inputValue(), initial.caption_settings.font);
  await btn("Previous word").click();
  await fill("Word text", "Test");
  assert.equal((await save()).tracks.english[0].text.trim().split(/\s+/)[2], "Test");
  await btn("Undo").click();
  assert.deepEqual((await save()).tracks, dragged.tracks);
  console.log(
    "English phrase, individual text and font, sizing, arrows, keyboard, drag, single undo, redo, reset and reload passed",
  );
  for (const [lang, font] of [
    ["Tamil", "Noto Sans Tamil"],
    ["Tanglish", "Poppins"],
  ]) {
    await tab(lang);
    const before = await save(),
      track = lang.toLowerCase();
    const cue = before.tracks[track][0];
    await page.locator(".wordTiming summary").click();
    await page.locator(".wordTiming .tools").first().locator("button").nth(0).click();
    assert.equal(await field("Word selection").inputValue(), "0");
    await field("Font").selectOption(font);
    await field("Word weight").selectOption("900");
    await fill("Word size", 80);
    await btn("Move word up").click({ modifiers: ["Shift"] });
    const after = await save();
    const all = structuredClone(before.tracks);
    all[track][0].wordStyles = {
      ...cue.wordStyles,
      0: { ...cue.wordStyles?.[0], font, weight: 900, font_size: 80, offsetY: -10 },
    };
    assert.deepEqual(after.tracks, all);
    await page.screenshot({ path: join(root, track + ".jpg") });
    console.log(lang, "word selected via transcript, all timings and neighboring styles preserved");
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator(".wordControls").scrollIntoViewIfNeeded();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({ path: join(root, "mobile.jpg") });
  await page.setViewportSize({ width: 1440, height: 960 });
  await tab("English");
  await save();
  assert.deepEqual(errors, []);
  await writeFile(join(root, "ids.json"), JSON.stringify([project_id]));
  if (process.env.CAPTION_TEST_RENDER) {
    await btn("Captioned MP4").click();
    await page.getByText("Download render ↓").waitFor({ timeout: 240000 });
    console.log("Full render", project_id);
  }
} catch (e) {
  await page.screenshot({ path: join(root, "failure.jpg") });
  console.error(errors);
  throw e;
} finally {
  await b.close();
}
