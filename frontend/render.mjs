import { readFile, rename, stat, writeFile, mkdir } from "node:fs/promises";
import { createReadStream } from "node:fs";
import { once } from "node:events";
import { join } from "node:path";
import { browser } from "./browser.mjs";
import { installRenderFonts } from "./render-fonts.mjs";

const plan = JSON.parse(await readFile(process.argv[2], "utf8"));
const registry = JSON.parse(
  await readFile(new URL("../shared/presets.json", import.meta.url), "utf8"),
).presets;
const source = await readFile(new URL("./src/lib/paint.js", import.meta.url), "utf8");
const root = process.argv[3];
await mkdir(root, { recursive: true });
const instance = await browser();
try {
  const page = await instance.newPage({ offline: true });
  await installRenderFonts(page, plan.customFonts, process.argv[4]);
  await page.addScriptTag({ content: source.replaceAll("export function ", "function ") });
  await page.evaluate(
    ({ plan, registry }) => {
      const canvas = document.createElement("canvas");
      canvas.width = plan.media.width;
      canvas.height = plan.media.height;
      const blank = canvas.toDataURL().split(",")[1];
      window.renderBatch = (from, to) => {
        const frames = [];
        for (let frame = from; frame < to; frame++) {
          const draw = paint(canvas, plan, frame / plan.rate, registry);
          frames.push(draw ? canvas.toDataURL("image/png").split(",")[1] : blank);
        }
        return frames;
      };
    },
    { plan, registry },
  );
  // Small independently recoverable PNG batches, keyed by the exact render plan.
  const step = 12;
  for (let i = 0; i < plan.frames; i += step) {
    const file = join(root, i + ".pngs"),
      end = Math.min(plan.frames, i + step);
    if (!(await stat(file).catch(() => null))) {
      const data = await page.evaluate(([i, end]) => window.renderBatch(i, end), [i, end]);
      await writeFile(file + ".partial", Buffer.concat(data.map((x) => Buffer.from(x, "base64"))));
      await rename(file + ".partial", file);
    }
    for await (const chunk of createReadStream(file)) {
      if (!process.stdout.write(chunk)) await once(process.stdout, "drain");
    }
    if (i % 60 === 0) console.error("FRAME", end);
  }
} finally {
  await instance.close();
}
