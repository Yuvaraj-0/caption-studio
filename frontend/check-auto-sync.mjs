// Run on an isolated test server. Pass an output directory and Tamil, Tanglish,
// and spoken-English video paths. The check uses the real local speech engines.
import { browser } from "./browser.mjs";
import { mkdir, writeFile } from "node:fs/promises";
import { join, parse } from "node:path";
import assert from "node:assert/strict";

const [root, ...files] = process.argv.slice(2);
const routes = [
  ["ta", "tamil", "kili"],
  ["mixed", "tanglish", "kili"],
  ["en", "english", "parakeet"],
];
assert.equal(files.length, routes.length);
await mkdir(root, { recursive: true });
const base = process.env.CAPTION_TEST_URL || "http://127.0.0.1:3107";
const b = await browser();
const page = await b.newPage({ viewport: { width: 1450, height: 970 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
try {
  for (const [i, file] of files.entries()) {
    const [lang, track, engine] = routes[i];
    const stem = parse(file).name;
    await page.goto(base);
    await page.getByLabel(/Spoken language/).selectOption(lang);
    assert.equal(await page.getByLabel(/Speech engine/).inputValue(), engine);
    await page.getByText("Audio and recognition options").click();
    assert.ok(await page.getByLabel("Sync words automatically").isChecked());
    await page.locator('input[type=file][accept*=".mov"]').setInputFiles(file);
    const submitted = page.waitForRequest((r) => r.url().endsWith("/api/jobs/transcribe"), {
      timeout: 60000,
    });
    await page.getByRole("button", { name: /Generate captions/ }).click();
    const body = (await submitted).postDataJSON();
    assert.equal(body.sync_words, true);
    assert.equal(body.reuse_captions, true);
    console.log("Submitted", stem, lang, engine);
    await page.waitForURL("**/editor/*", { timeout: 300000 });
    await page.locator(".cue").first().waitFor();
    const id = page.url().split("/").pop();
    const load = async () => (await page.request.get(base + "/api/projects/" + id)).json();
    const doc = await load();
    await writeFile(join(root, stem + ".json"), JSON.stringify(doc));
    assert.equal(doc.caption_settings.language_mode, track);
    assert.equal(doc.analysis.engine, engine);
    assert.ok(doc.analysis.word_sync.enabled);
    const tracks = doc.analysis.word_sync.tracks;
    assert.deepEqual(Object.keys(tracks).sort(), lang === "en" ? ["english"] : ["tamil", "tanglish"]);
    for (const [key, result] of Object.entries(tracks)) {
      assert.equal(result.unresolved, 0);
      let total = 0;
      for (const c of doc.tracks[key]) {
        assert.deepEqual(
          c.tokens.map((t) => t.text),
          c.text.trim().split(/\s+/),
        );
        let cursor = c.start;
        for (const t of c.tokens) {
          assert.ok(cursor <= t.start && t.start < t.end && t.end <= c.end);
          cursor = t.end;
          total++;
        }
      }
      assert.equal(total, result.words);
      assert.ok(total > 0);
    }
    const words = tracks[track].words;
    const tag = page.getByText("Word sync · " + words + "/" + words, { exact: true });
    await tag.waitFor();
    assert.equal(await page.getByRole("button", { name: "Sync words", exact: true }).count(), 0);
    await page.reload();
    await tag.waitFor();
    assert.deepEqual((await load()).tracks, doc.tracks);
    const last = doc.tracks[track].at(-1).tokens.at(-1);
    await page.locator("video").evaluate((v, t) => (v.currentTime = t), (last.start + last.end) / 2);
    await page.locator(".wordTiming .playing").filter({ hasText: last.text }).waitFor({ state: "attached" });
    await page.locator(".wordTiming summary").click();
    await page.screenshot({ path: join(root, stem + ".jpg") });
    console.log("Verified", stem, tracks);
    assert.deepEqual(errors, []);
  }
} catch (e) {
  console.error((await page.locator("body").innerText()).slice(0, 900));
  throw e;
} finally {
  await b.close();
}
