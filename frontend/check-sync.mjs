// Run only on a test server. Import an unaligned Kili backup as a fresh copy.
import { browser } from "./browser.mjs";
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import assert from "node:assert/strict";
const root = process.argv[2],
  input = process.argv[3];
const base = process.env.CAPTION_TEST_URL || "http://127.0.0.1:3107";
const b = await browser();
try {
  const original = JSON.parse(await readFile(input, "utf8"));
  const page = await b.newPage({ viewport: { width: 1450, height: 970 } });
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const r = await page.request.post(base + "/api/projects/import", { data: { document: original } });
  assert.ok(r.ok(), await r.text());
  const { project_id } = await r.json();
  const doc = async () => (await page.request.get(base + "/api/projects/" + project_id)).json();
  const button = (name) => page.getByRole("button", { name, exact: true });
  await page.goto(base + "/editor/" + project_id);
  await button("Sync words").click();
  await button("Cancel sync").waitFor();
  await page
    .getByRole("status")
    .filter({ hasText: /Synced 7 Tanglish and 6 Tamil/ })
    .waitFor({ timeout: 180000 });
  await button("Saved").waitFor();
  const updated = await doc();
  assert.deepEqual(updated.original, original.original);
  assert.deepEqual(updated.tracks.english, original.tracks.english);
  for (const lang of ["tamil", "tanglish"]) {
    for (const [i, c] of updated.tracks[lang].entries()) {
      const old = original.tracks[lang][i];
      assert.deepEqual({ ...c, timing: old.timing, tokens: old.tokens }, old);
      if (old.timing === "phrase-only") assert.equal(c.timing, "aligned");
      else assert.deepEqual(c, old);
      assert.deepEqual(
        c.tokens.map((t) => t.text),
        c.text.split(/\s+/),
      );
      let prev = c.start;
      for (const token of c.tokens) {
        assert.ok(token.start >= prev && token.start < token.end && token.end <= c.end);
        prev = token.end;
      }
    }
  }
  await button("Undo").click();
  await button("Saved").waitFor();
  assert.deepEqual((await doc()).tracks, original.tracks);
  await button("Redo").click();
  await button("Saved").waitFor();
  await page.reload();
  await page.locator(".cue").first().waitFor();
  assert.deepEqual((await doc()).tracks, updated.tracks);
  assert.equal(await button("Sync words").count(), 0);
  await page.locator("video").evaluate((v) => (v.currentTime = 14.25));
  // Seeking remounts the word inspector with the newly selected cue.
  await page.locator(".wordTiming .playing").filter({ hasText: "varaikkum" }).waitFor({ state: "attached" });
  await page.locator(".wordTiming summary").click();
  await page.locator(".wordTiming .playing").filter({ hasText: "varaikkum" }).waitFor();
  await page.screenshot({ path: join(root, "aligned.jpg") });
  assert.deepEqual(errors, []);
  await writeFile(join(root, "aligned.json"), JSON.stringify(updated));
  console.log(
    "Passed word sync, untouched edits, timing bounds, undo, redo, persistence and active word while seeking",
  );
} finally {
  await b.close();
}
