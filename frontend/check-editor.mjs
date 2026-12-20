import { browser } from "./browser.mjs";
import assert from "node:assert/strict";
import { join } from "node:path";
import { readFile } from "node:fs/promises";
const base = process.env.CAPTION_TEST_URL || "http://127.0.0.1:3107";
const root = process.argv[2],
  file = process.argv[3];
if (!root || !file) throw Error("Specify QA directory and authorized video");
const b = await browser();
try {
  const page = await b.newPage({ viewport: { width: 1430, height: 930 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("response", (r) => {
    if (r.status() >= 400) console.error(r.status(), r.url());
  });
  const btn = (name) => page.getByRole("button", { name, exact: true });
  const select = (label) => page.getByLabel(label, { exact: true });
  page.setDefaultTimeout(12000);
  await page.goto(base);
  await page.locator(".drop input[type=file]").setInputFiles(file);
  const language = page.getByLabel("Spoken language");
  const engine = page.getByLabel("Speech engine");
  assert.equal(await language.inputValue(), "mixed");
  assert.equal(await engine.inputValue(), "kili");
  await language.selectOption("en");
  assert.equal(await engine.inputValue(), "parakeet");
  await language.selectOption("ta");
  assert.equal(await engine.inputValue(), "kili");
  await language.selectOption("auto");
  assert.equal(await engine.inputValue(), "fast");
  await language.selectOption("mixed");
  assert.equal(await engine.inputValue(), "kili");
  await page.getByText("Audio and recognition options").click();
  await page.getByLabel("Reuse saved captions for identical audio").uncheck();
  await page.getByText("Audio and recognition options").click();
  await page.screenshot({ path: join(root, "home.jpg"), fullPage: true });
  await page.getByText(/Generate captions/).click();
  await page.waitForURL("**/editor/*", { timeout: 120000 });
  await page.locator(".cue").first().waitFor();
  await page.waitForTimeout(900);
  console.log(
    "Video",
    await page
      .locator("video")
      .evaluate((v) => [v.readyState, v.videoWidth, v.videoHeight, v.error?.message]),
  );
  await page.screenshot({ path: join(root, "editor.jpg"), fullPage: true });
  assert.equal(await page.locator(".tile").count(), 45);
  const first = () => page.locator(".cue textarea").first();
  const firstText = await first().inputValue();
  const tamil = page.getByRole("button", { name: /Tamil · Source/ });
  await tamil.click();
  await first().focus();
  const session = await page.context().newCDPSession(page);
  await session.send("Input.imeSetComposition", { text: "தமிழ்", selectionStart: 5, selectionEnd: 5 });
  await session.send("Input.insertText", { text: "தமிழ் " });
  assert.match(await first().inputValue(), /தமிழ்/);
  await btn("Split").click();
  await btn("Undo").click();
  await btn("Redo").click();
  await btn("Merge").click();
  await btn("Tanglish").click();
  let inflight = 0,
    maxWrites = 0;
  await page.route("**/api/projects/*", async (route) => {
    if (route.request().method() !== "PATCH") return route.continue();
    inflight++;
    maxWrites = Math.max(maxWrites, inflight);
    const response = await route.fetch();
    await new Promise((resolve) => setTimeout(resolve, 750));
    inflight--;
    await route.fulfill({ response });
  });
  await first().fill(firstText + " change");
  await page.waitForTimeout(510);
  await first().fill(firstText + " test");
  await page.getByRole("button", { name: /English · Translation/ }).click();
  await page.getByRole("button", { name: /Review ·/ }).click();
  await page.locator(".cue button").nth(1).click();
  assert.ok(await page.locator("video").evaluate((v) => v.currentTime > 0));
  await page.locator(".cue button").first().click();
  await page.getByRole("button", { name: /Review ·/ }).click();
  await btn("Selected only").click();
  await page.locator(".diff").waitFor({ timeout: 30000 });
  await btn("Accept changes").click();
  await first().fill("A test translation");
  await btn("Tanglish").click();
  await btn("Gold Leaf").click();
  await btn("Apply to entire video").click();
  await select("Apply style to").selectOption("Word");
  await btn("Vector Lock").click();
  const download = page.waitForEvent("download");
  await btn("SRT").click();
  const exported = await download;
  assert.match(await readFile(await exported.path(), "utf8"), /test/);
  await page.reload();
  await page.locator(".cue").first().waitFor();
  assert.equal(await first().inputValue(), firstText + " test");
  const id = page.url().split("/").at(-1);
  const doc = await (await page.request.get(base + "/api/projects/" + id)).json();
  assert.equal(doc.analysis.engine, "kili");
  assert.equal(doc.analysis.enhanced, true);
  assert.ok(!doc.analysis.reused);
  assert.equal(doc.tracks.english[0].text, "A test translation");
  assert.equal(doc.tracks.tanglish[0].wordStyles[0].preset, "vector_lock");
  assert.equal(doc.caption_settings.preset, "gold_leaf");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: join(root, "mobile.jpg"), fullPage: true });
  assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
  assert.equal(maxWrites, 1);
  if (process.env.CAPTION_TEST_REPEAT) {
    await page.goto(base);
    await page.locator(".drop input[type=file]").setInputFiles(file);
    await language.selectOption("ta");
    await page.getByText(/Generate captions/).click();
    await page.waitForURL("**/editor/*", { timeout: 120000 });
    await page.getByText(/Saved captions · Exact audio match/).waitFor();
    assert.match(await page.locator(".tabs .active").innerText(), /Tamil/);
    const original = JSON.parse(await readFile(process.env.CAPTION_TEST_REPEAT, "utf8"));
    for (const [key, label] of [
      ["tamil", /Tamil · Source/],
      ["tanglish", /^Tanglish$/],
      ["english", /English · Translation/],
    ]) {
      await page.getByRole("button", { name: label }).click();
      assert.deepEqual(
        await page.locator(".cue textarea").evaluateAll((list) => list.map((el) => el.value)),
        original.tracks[key].map((c) => c.text),
      );
    }
    console.log("Repeat upload restored the complete Tamil, Tanglish and English captions.");
  }
  if (process.env.CAPTION_TEST_ENGLISH) {
    await page.goto(base);
    await page.locator(".drop input[type=file]").setInputFiles(process.env.CAPTION_TEST_ENGLISH);
    await language.selectOption("en");
    await page.getByText(/Generate captions/).click();
    await page.waitForURL("**/editor/*", { timeout: 120000 });
    await page.locator(".cue textarea").first().waitFor();
    assert.match(await page.locator(".tabs .active").innerText(), /English/);
    const words = (
      await page.locator(".cue textarea").evaluateAll((list) => list.map((el) => el.value))
    ).join(" ");
    assert.match(words, /yes,? yes/i);
    assert.match(words, /don't delete/i);
    const enId = page.url().split("/").at(-1);
    const enDoc = await (await page.request.get(base + "/api/projects/" + enId)).json();
    assert.equal(enDoc.analysis.engine, "parakeet");
    await page.getByText("Reuse captions on repeat uploads").click();
    await btn("Remember captions").click();
    await page.getByText(/Saved for repeat uploads · english/).waitFor();
    page.once("dialog", (dialog) => dialog.accept());
    await btn("Forget saved copy").click();
    await page.getByText("Saved copy removed.").waitFor();
    console.log("Parakeet English-only upload, repetition and negation passed.");
  }
  for (const backup of process.argv.slice(4)) {
    await page.goto(base);
    await page.locator('input[accept=".json"]').setInputFiles(backup);
    await page.waitForURL("**/editor/*");
    await page.locator(".cue").first().waitFor();
    for (const [lang, label] of [
      ["tamil", /Tamil · Source/],
      ["tanglish", /^Tanglish$/],
      ["english", /English · Translation/],
    ]) {
      await page.getByRole("button", { name: label }).click();
      const download = page.waitForEvent("download");
      await btn("SRT").click();
      const dest = await (await download).path();
      assert.equal(
        await readFile(dest, "utf8"),
        await readFile(backup.replace(/\.project\.json$/, "." + lang + ".srt"), "utf8"),
      );
    }
    console.log("Verified project import and all three SRT exports", backup);
  }
  assert.deepEqual(errors, []);
  console.log(
    "Passed browser upload, IME, split/merge, history, tracks, styles, reload, subtitle download, mobile",
    id,
  );
} finally {
  await b.close();
}
