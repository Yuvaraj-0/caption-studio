// Sample the actual Canvas calls, including transforms, paint, masks and cursor.
// check-styles.mjs compares the resulting pixels against the offline renderer.
import { readFile } from "node:fs/promises";
import { browser } from "./browser.mjs";
import { installRenderFonts } from "./render-fonts.mjs";
const registry = JSON.parse(await readFile(new URL("../shared/presets.json", import.meta.url))).presets;
const js = await readFile(new URL("./src/lib/paint.js", import.meta.url), "utf8");
const b = await browser();
try {
  const page = await b.newPage({ offline: true });
  await installRenderFonts(page);
  await page.addScriptTag({ content: js.replaceAll("export function ", "function ") });
  console.log(
    await page.evaluate((registry) => {
      function check(ok, message) {
        if (!ok) throw new Error(message);
      }
      const near = (a, b) => Math.abs(a - b) < 0.0001;
      const canvas = document.createElement("canvas");
      canvas.width = 1920;
      canvas.height = 1080;
      const ctx = canvas.getContext("2d");
      let calls;
      for (const op of ["fillText", "strokeText", "roundRect", "clip"]) {
        const real = ctx[op].bind(ctx);
        ctx[op] = (...args) => {
          const { a, b, e, f } = ctx.getTransform();
          calls.push({
            op,
            args,
            text: args[0],
            x: e,
            y: f,
            scale: Math.hypot(a, b),
            angle: (Math.atan2(b, a) * 180) / Math.PI,
            alpha: ctx.globalAlpha,
            blur: ctx.shadowBlur,
            offset: ctx.shadowOffsetY,
            fill: ctx.fillStyle,
            stroke: ctx.strokeStyle,
            font: ctx.font,
          });
          return real(...args);
        };
      }
      function frame(preset, time, { text = "one idea here", settings = {}, changes = {} } = {}) {
        const tokens = text
          .split(" ")
          .map((text, i) => ({ text, start: i * 0.6, end: i * 0.6 + 0.5, id: "token" + i }));
        const cue = {
          text,
          start: 0,
          end: tokens.length * 0.6,
          id: "sample",
          timing: "provider",
          tokens,
          ...changes,
        };
        calls = [];
        const draw = paint(
          canvas,
          {
            cues: [cue],
            media: { width: 1920, height: 1080 },
            settings: { preset, font_size: 76, margin_pct: 0.2, ...settings },
          },
          time,
          registry,
        );
        const kind = (op) => calls.filter((c) => c.op === op);
        return {
          draw,
          fills: kind("fillText"),
          strokes: kind("strokeText"),
          boxes: kind("roundRect"),
          clips: kind("clip"),
        };
      }
      // The middle of three identical words must keep its own font and position
      // while another word is speaking, during pauses and without token timings.
      for (const [text, font] of [
        ["நீ நீ நீ", "Noto Sans Tamil"],
        ["nee nee nee", "Poppins"],
        ["go go go", "Montserrat"],
      ]) {
        const type = { font, weight: 800, font_size: 92 };
        const style = { ...type, offsetX: 21, offsetY: -36 };
        const render = (time, edit, extra = {}) =>
          frame("box_highlight", time, {
            text,
            settings: { font: "Inter", weight: 400 },
            changes: { wordStyles: { 1: edit }, ...extra },
          });
        const start = render(0.4, type);
        for (const [time, active] of [
          [0.4, 0],
          [0.55, -1],
          [1.0, 1],
          [1.5, 2],
        ]) {
          const { draw, fills, boxes } = render(time, style);
          check(draw.active === active, "word edits changed timing");
          for (const [i, f] of fills.entries()) {
            const original = start.fills[i];
            check(f.font === original.font, "active word changed font");
            check(
              near(f.x - original.x, i === 1 ? 21 : 0) && near(f.y - original.y, i === 1 ? -36 : 0),
              "position leaked",
            );
            check(
              i === 1 ? f.font.includes(font) && f.font.includes("800 92px") : f.font.includes("76px Inter"),
              "wrong font " + f.font,
            );
          }
          if (active === 1) {
            const [x, y, w, h] = boxes.at(-1).args;
            check(
              near(x + w / 2, fills[1].x) && near(y + h / 2, fills[1].y),
              "word highlight missed its target",
            );
          }
        }
        const phrase = render(0.2, style, { timing: "phrase-only", tokens: [] });
        check(
          phrase.fills[1].font === start.fills[1].font && near(phrase.fills[1].y, start.fills[1].y - 36),
          "untimed word edit",
        );
        const page = frame("minimal_fade", 2.25, {
          text: text + " go",
          settings: { pageWords: 2 },
          changes: { wordStyles: { 3: style } },
        });
        check(
          page.draw.words[1].index === 3 && page.fills[1].font.includes(font),
          "wrong word on second page",
        );
        const edge = render(0.2, { ...style, offsetY: -16000, offsetX: 16000 }).draw.words[1];
        check(edge.top >= 0 && edge.left + edge.width <= 1, "word left the frame");
      }
      const pop = frame("hormozi_pop", 0);
      check(
        pop.fills[0].text === "ONE" &&
          near(pop.fills[0].scale, 0.8) &&
          pop.strokes[0].stroke === "#000000" &&
          pop.fills[0].fill === "#ffe737" &&
          pop.fills[1].fill === "#ffffff",
        "Hormozi casing, scale and stroke",
      );
      check(
        near(frame("hormozi_pop", 0.21).fills[0].scale, 1) &&
          near(frame("hormozi_pop", 0.6).fills[1].scale, 0.8),
        "Hormozi word retrigger",
      );
      for (const [t, z] of [
        [0, 1],
        [0.12, 1.2],
        [0.24, 1],
      ]) {
        const f = frame("beast_bounce", t);
        check(
          near(f.fills[0].scale, z) && f.strokes[0].offset > 0 && near(f.fills[1].scale, 1),
          "Bounce " + t,
        );
      }
      const glow = frame("karaoke_glow", 0.05),
        later = frame("karaoke_glow", 0.78);
      const centers = (f) =>
        JSON.stringify([...new Set(f.fills.map((c) => [c.text, c.x, c.y, c.scale].join()))]);
      check(
        centers(glow) === centers(later) &&
          glow.fills[0].fill === "#55ff79" &&
          later.fills[0].fill === "#ffffff" &&
          later.fills[1].fill === "#55ff79",
        "Stationary karaoke",
      );
      check(
        frame("karaoke_glow", 0.55).fills.every((c) => c.fill === "#ffffff"),
        "Glow during silence",
      );
      for (let count = 3; count <= 32; count++) {
        const words = Array.from({ length: count }, (_, i) => "part" + i);
        for (let i = 0; i < count; i++) {
          const f = frame("karaoke_glow", i * 0.6 + 0.02, { text: words.join(" ") });
          check(
            f.draw.lines.every((l) => l.split(" ").length >= 3 && l.split(" ").length <= 5) &&
              f.fills.some((c) => c.text === words[i] && c.fill === "#55ff79"),
            "Karaoke grouping " + count + "/" + i,
          );
        }
      }
      const pos = [0.32, 0.63, 0.84].map((t) => frame("box_highlight", t).boxes[0].args[0]);
      check(
        pos[0] < pos[1] && pos[1] < pos[2] && !frame("box_highlight", 0.55).boxes.length,
        "Box easing and pause",
      );
      const tamil = { text: "காலை வணக்கம்" };
      const begin = frame("typewriter_reveal", 0.03, tamil);
      check(
        begin.fills.length === 1 && begin.fills[0].text === "கா" && begin.boxes.length === 1,
        "Tamil graphemes and cursor",
      );
      check(
        frame("typewriter_reveal", 0.55, tamil).boxes.length === 0 &&
          frame("typewriter_reveal", 0.98, tamil).boxes.length === 1,
        "Cursor blink",
      );
      const untimed = frame("typewriter_reveal", 0.2, { changes: { timing: "phrase-only", tokens: [] } });
      check(untimed.fills.length === 1 && untimed.draw.active === -1, "Untimed typing");
      const slide = frame("slide_up_mask", 0.02),
        after = frame("slide_up_mask", 0.2);
      check(
        slide.clips.length === 1 &&
          slide.fills.length === 1 &&
          slide.fills[0].y > after.fills[0].y &&
          frame("slide_up_mask", 0.84).fills.length === 2,
        "Masked reveal",
      );
      const neon = (t) => frame("neon_sign", t).fills[0];
      check(
        neon(0.05).alpha > neon(0.1).alpha &&
          neon(0.25).alpha === 1 &&
          neon(0.25).blur > 10 &&
          neon(0.25).fill === "#5ff9ff",
        "Neon ignition",
      );
      const fade = (t) => frame("minimal_fade", t, { text: "ONE GOOD IDEA" }).fills[0];
      check(
        near(fade(0).y - fade(0.15).y, 10) &&
          near(fade(0.075).alpha, 0.5) &&
          fade(0.15).alpha === 1 &&
          fade(0).text === "One" &&
          !frame("minimal_fade", 0.15).strokes.length,
        "150 ms fade",
      );
      const grad = frame("gradient_pop", 0);
      check(
        grad.fills[0].fill instanceof CanvasGradient &&
          grad.strokes[0].stroke === "#ffffff" &&
          near(grad.fills[0].angle, 3) &&
          near(frame("gradient_pop", 0.6).fills[1].angle, -3),
        "Gradient tilt",
      );
      const shake = (time, wordStyles) => frame("shake_glitch", time, { changes: { wordStyles } }).fills;
      check(
        shake(0.1).length === 3 &&
          shake(0.63).length === 5 &&
          shake(0.88).length === 3 &&
          shake(0.63, { 1: { emphasize: false } }).length === 3 &&
          shake(0.02, { 0: { emphasize: true } }).length === 5,
        "Glitch emphasis and manual override",
      );
      check(
        shake(0.64)
          .filter((c) => c.text !== "idea")
          .every((c) => c.fill === "#ffffff"),
        "Glitch isolation",
      );
      for (const [key, style] of Object.entries(registry).filter(([, s]) => s.category === "Animated")) {
        const reduced = frame(key, 0.01, { settings: { reduceMotion: true } });
        check(
          reduced.draw.active === -1 &&
            reduced.fills.length >= 3 &&
            reduced.fills.every((c) => near(c.scale, 1) && near(c.angle, 0) && c.alpha === 1),
          key + " reduced motion",
        );
        check(reduced.fills[0].font.includes(style.font), key + " font");
        check(!frame(key, 1.81).draw, key + " end");
      }
      return "All ten animation curves, emphasis, timing gaps, Tamil shaping, 3–5 word layout, font selection and reduced motion passed.";
    }, registry),
  );
} finally {
  await b.close();
}
