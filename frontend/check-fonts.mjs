// Use an isolated app with an uploaded video and an editable project backup.
import { browser } from "./browser.mjs";
import { installRenderFonts } from "./render-fonts.mjs";
import assert from "node:assert/strict";
import { join } from "node:path";
import { readFile, writeFile } from "node:fs/promises";
const [root, projectFile, upload] = process.argv.slice(2);
const base = process.env.CAPTION_TEST_URL || "http://127.0.0.1:3107";
const app = await browser();
const page = await app.newPage({ viewport: { width: 1450, height: 970 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const btn = (name) => page.getByRole("button", { name, exact: true });
const font = page.getByLabel("Font", { exact: true });
const save = () => btn("Saved").waitFor();
const load = async () =>
  (await page.request.get(base + "/api/projects/" + page.url().split("/").pop())).json();
const shot = (name) => page.screenshot({ path: join(root, name + ".jpg") });
const project = JSON.parse(await readFile(projectFile, "utf8"));
const families = JSON.parse(await readFile(new URL("../shared/fonts.json", import.meta.url)));
const open = async () => {
  const r = await page.request.post(base + "/api/projects/import", { data: { document: project } });
  assert.ok(r.ok(), await r.text());
  const { project_id } = await r.json();
  await page.goto(base + "/editor/" + project_id);
  await font.waitFor();
  return project_id;
};
const signatures = (target) =>
  target.evaluate((families) => {
    const c = document.createElement("canvas");
    c.width = 830;
    c.height = 120;
    const x = c.getContext("2d");
    const fonts = [...new Set(families.map((f) => f.family))];
    return fonts.map((f) => {
      x.clearRect(0, 0, 830, 120);
      x.font = '700 42px "' + f + '", "Noto Sans Tamil", sans-serif';
      const tamil = families.some((m) => m.family === f && /-tamil-\d+-normal/.test(m.file));
      x.fillText(tamil ? "தமிழ் வாழ்க்கை குற்றச்சாட்டு ஸ்ரீ" : "One great idea · Tanglish", 5, 70);
      return c.toDataURL();
    });
  }, families);
const add = async (file) => {
  const dialog = page.waitForEvent("filechooser");
  await btn("Add font").click();
  await (await dialog).setFiles(file);
};
try {
  const id = await open();
  const before = await load();
  const previews = await signatures(page);
  assert.equal(new Set(previews).size, previews.length);
  const offline = await app.newPage({ offline: true });
  await installRenderFonts(offline);
  const exported = await signatures(offline);
  assert.equal(exported.length, previews.length);
  for (const [i, data] of exported.entries()) assert.ok(data === previews[i], "font mismatch at " + i);
  await offline.close();
  console.log("All", previews.length, "families distinct and identical in live and offline canvases");
  await shot("font-picker");
  await add({ name: "broken.ttf", mimeType: "font/ttf", buffer: Buffer.from("invalid") });
  await page.locator(".fontPicker [role=alert]").waitFor();
  assert.equal((await load()).revision, before.revision);
  await font.selectOption("Oswald");
  await save();
  assert.equal((await load()).caption_settings.font, "Oswald");
  const post = page.waitForResponse((r) => r.url().endsWith("/api/fonts") && r.request().method() === "POST");
  await add(upload);
  const response = await post;
  assert.ok(response.ok(), await response.text());
  const face = await response.json();
  await page.getByText(/Saved on this Mac/).waitFor();
  await save();
  assert.equal(await font.inputValue(), face.family);
  const doc = await load();
  assert.equal(doc.caption_settings.font, face.family);
  assert.deepEqual(doc.tracks, before.tracks);
  assert.deepEqual(doc.original, before.original);
  await btn("Undo").click();
  await save();
  assert.equal(await font.inputValue(), "Oswald");
  await btn("Redo").click();
  await save();
  await page.reload();
  await font.waitFor();
  assert.equal(await font.inputValue(), face.family);
  await shot("custom-font");
  const count = await font.locator('optgroup[label="My fonts"] option').count();
  await add(upload);
  await btn("Add font").waitFor();
  await page.waitForFunction(() => !document.querySelector(".addFont").disabled);
  await save();
  assert.equal(await font.locator('optgroup[label="My fonts"] option').count(), count);
  await page.locator(".tabs button").filter({ hasText: "Tamil" }).click();
  await font.selectOption("Baloo Thambi 2");
  await save();
  assert.equal((await load()).caption_settings.font, "Baloo Thambi 2");
  await shot("tamil");
  await page.locator(".tabs button").filter({ hasText: "English" }).click();
  await font.selectOption("Playfair Display");
  await save();
  assert.equal((await load()).caption_settings.font, "Playfair Display");
  await btn("Tanglish").click();
  await save();
  assert.equal(await font.inputValue(), face.family);
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
  await page.locator(".fontPicker").scrollIntoViewIfNeeded();
  await shot("mobile");
  await page.setViewportSize({ width: 1450, height: 970 });
  assert.deepEqual(errors, []);
  await writeFile(join(root, "ids.json"), JSON.stringify([id]));
  console.log(
    "Passed custom font upload, rejection, deduplication, Undo/Redo, persistence, mobile and language isolation",
    id,
  );
  if (process.env.CAPTION_TEST_RENDER) {
    await btn("Captioned MP4").click();
    await page.getByText("Download render ↓").waitFor({ timeout: 240000 });
    console.log("Full video exported", id);
  }
  await open();
  await font.selectOption(face.family);
  await save();
  assert.equal((await load()).caption_settings.font, face.family);
  console.log("Reused custom font on second project");
} finally {
  await app.close();
}
