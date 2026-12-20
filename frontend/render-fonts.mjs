import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { loadFonts } from "./src/lib/fonts.mjs";

export async function installRenderFonts(page, custom = [], directory) {
  const manifest = JSON.parse(await readFile(new URL("../shared/fonts.json", import.meta.url), "utf8"));
  const files = await Promise.all(
    manifest.map(async (face) => ({
      ...face,
      data: await readFile(new URL("./public/fonts/" + face.file, import.meta.url), "base64"),
    })),
  );
  for (const face of custom) {
    if (!directory || !/^CCFont_[a-f0-9]{64}$/.test(face.family)) throw Error("Invalid custom font");
    files.push({ ...face, data: await readFile(join(directory, face.family), "base64") });
  }
  await page.evaluate(loadFonts, files);
}
