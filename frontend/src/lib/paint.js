// Match whole words, including Tamil combining marks. Suggestions are local
// and purely visual, leaving the transcript and subtitle exports unchanged.
const subjects = [
  ["💡", "idea ideas tip tips solution advice யோசனை ஐடியா தகவல் information"],
  ["🚀", "launch growth grow start success vetri வெற்றி தொடக்கம் வளர்ச்சி"],
  ["🎯", "goal target leads ads marketing இலக்கு விளம்பரம்"],
  ["💰", "money cost price sales budget பணம் ரூபாய் விலை செலவு panam selavu"],
  ["💼", "business work job client வேலை தொழில் வியாபாரம் velai"],
  ["🎬", "video cinema film edit editing படம் வீடியோ காணொளி சினிமா padam"],
  ["💻", "code coding computer developer software tools கணினி"],
  ["🌐", "website websites hosting domain online இணையம் வலைத்தளம்"],
  ["🤖", "ai chatgpt gemini automation robot automatic"],
  ["🔗", "link links portfolio லிங்க் இணைப்பு"],
  ["💬", "comment comments reply message dm சொல்லுங்க sollunga கருத்து"],
  ["📱", "phone mobile app instagram iphone தொலைபேசி மொபைல்"],
  ["🔔", "follow subscribe notification சப்ஸ்கிரைப் பின்தொடருங்கள்"],
  ["📚", "learn learning education school study books படிப்பு கல்வி பள்ளி"],
  ["⏰", "time today now minute minutes நேரம் இன்று இன்னைக்கு innaikku"],
  ["❤️", "love favorite heart காதல் அன்பு பிடிக்கும் kaadhal"],
  ["🙌", "thanks welcome hello vanakkam nandri நன்றி வணக்கம்"],
  ["🔥", "best amazing super trending viral அருமை சூப்பர் சிறந்த"],
  ["✨", "new design beautiful creation creative புதிய அழகு pudhu"],
  ["🎵", "music song பாடல் இசை paattu"],
  ["🍲", "food cooking eat சாப்பாடு உணவு சமையல்"],
  ["✈️", "travel flight trip பயணம் சுற்றுலா"],
];
const icons = new Map(subjects.flatMap(([emoji, terms]) => terms.split(" ").map((term) => [term, emoji])));
export function suggestion(text) {
  const matches = [];
  let emoji = "";
  text
    .trim()
    .split(/\s+/u)
    .forEach((token, i) => {
      const term = token
        .toLowerCase()
        .normalize("NFC")
        .split("-")[0]
        .replace(/^[^\p{L}\p{M}\p{N}]+|[^\p{L}\p{M}\p{N}]+$/gu, "");
      const icon = icons.get(term) || (/^\d+(?:[.,/]\d+)*$/.test(term) ? "🔢" : "");
      if (icon) {
        emoji ||= icon;
        matches.push(i);
      }
    });
  return { emoji, matches };
}

// Shape and wrap the complete phrase first. Only the visible prefix changes as
// the cursor advances, so partial words never cause line breaks or re-centering.
const graphemes = new Intl.Segmenter(undefined, { granularity: "grapheme" });
function typewriter(tokens, stamps, time, cue, speed) {
  const letters = tokens.map((t) => Array.from(graphemes.segment(t), (part) => part.segment));
  const fraction = (span) =>
    Math.max(
      0,
      Math.min(
        1,
        (time - span.start) / Math.max(0.001, (span.end - span.start) * Math.min(0.94, 0.72 / speed)),
      ),
    );
  let cursor = 0;
  let remaining = Math.ceil(letters.reduce((n, word) => n + word.length, 0) * fraction(cue));
  const visible = letters.map((word, i) => {
    const count = stamps ? Math.ceil(word.length * fraction(stamps[i])) : Math.min(remaining, word.length);
    remaining -= count;
    if (count > 0 || (stamps && time >= stamps[i].start)) cursor = i;
    return word.slice(0, count).join("");
  });
  return { visible, cursor, blink: (time - cue.start) % 0.86 < 0.52 };
}

function sentenceCase(tokens) {
  // Preserve mixed-case names, acronyms and the underlying subtitle text.
  const upper = tokens.every((t) => t === t.toUpperCase());
  return tokens.map((t, i) => {
    const word = upper && !/^(AI|PDF|DM|URL|API|I|4K)\b/.test(t) ? t.toLowerCase() : t;
    return !i || /[.!?]$/.test(tokens[i - 1]) ? word.replace(/\p{L}/u, (c) => c.toUpperCase()) : word;
  });
}

// This function runs unchanged in the editor, preset thumbnails and offline renderer.
export function paint(canvas, plan, time, registry) {
  const ctx = canvas.getContext("2d");
  const { media, cues, settings, overrides = {} } = plan;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  let lo = 0,
    hi = cues.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (cues[mid].start <= time) lo = mid + 1;
    else hi = mid;
  }
  const cue = cues[lo - 1];
  if (!cue || time >= cue.end || !cue.text.trim()) return null;
  const shared = cue.ignoreSharedStyles ? {} : overrides;
  const local = { ...settings, ...shared.per_segment?.[cue.id], ...cue.style };
  const original = cue.text.trim().split(/\s+/u);
  const timed =
    !settings.reduceMotion &&
    !local.reduceMotion &&
    cue.tokens?.length === original.length &&
    !["estimated", "phrase-only"].includes(cue.timing);
  const playing = timed ? cue.tokens.findIndex((w) => w.start <= time && time < w.end) : -1;
  const karaoke = local.preset === "karaoke_glow" && !local.pageWords;
  const pageSize = (timed && local.pageWords) || original.length;
  // Keep the preceding page readable during a gap, with no active word.
  const position = timed && playing < 0 ? cue.tokens.findLastIndex((w) => w.start <= time) : playing;
  let offset = Math.floor(Math.max(0, position) / pageSize) * pageSize;
  let endIndex = offset + pageSize;
  // Balance longer timed phrases over pages, avoiding a one-word final page.
  if (timed && karaoke && original.length > 10) {
    const pages = Math.ceil(original.length / 10);
    const page = Math.floor((Math.max(0, position) * pages) / original.length);
    offset = Math.ceil((page * original.length) / pages);
    endIndex = Math.ceil(((page + 1) * original.length) / pages);
  }
  const active = playing < 0 ? -1 : playing - offset;
  const wordStyle = (i) => ({
    ...shared.per_word?.[cue.tokens?.[offset + i]?.id],
    ...cue.wordStyles?.[offset + i],
  });
  // A spoken word can trigger an effect, but never change its neighbors' type
  // or reflow the line as playback advances. Shape every word, even in gaps.
  const styles = original.slice(offset, endIndex).map((_, i) => wordStyle(i));
  const change = { ...styles[active] };
  for (const field of ["font", "weight", "font_size", "x", "margin_pct", "offsetX", "offsetY", "base_color"])
    delete change[field];
  const key = change.preset || local.preset;
  const s = { ...registry[key], ...local, ...change };
  const animated = registry[key].category === "Animated";
  const display = key === "minimal_fade" && !s.caps ? sentenceCase(original) : original;
  const tokens = display.slice(offset, endIndex).map((t) => (s.caps ? t.toUpperCase() : t));
  const hints = s.autoEmoji || s.autoEmphasis ? suggestion(cue.text) : { emoji: "", matches: [] };
  const emoji = cue.emoji ?? (s.autoEmoji ? hints.emoji : "");
  const id = registry[key].id;
  const factor = Math.min(media.width, media.height) / 1080;
  const W = media.width / factor,
    H = media.height / factor;
  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const safe = clamp(s.safeWidth ?? (W < H ? 0.82 : 0.86), 0.45, 0.94) * W;
  const maxWidth = (safe - 132) / (key === "beast_bounce" ? 1.2 : 1);
  const motion = !settings.reduceMotion && !s.reduceMotion;
  const speed = clamp(s.speed ?? 1, 0.2, 4);
  const power = motion ? clamp(s.intensity ?? 1, 0, 2) : 0;
  const ease = (x) => 1 - (1 - clamp(x)) ** 3;
  const ramp = (t, d) => (motion ? ease((t * speed) / Math.min(0.14, d * 0.45)) : 1);
  const startsAt = offset ? cue.tokens[offset].start : cue.start;
  const endsAt = cue.tokens[endIndex]?.start ?? cue.end;
  const enter = ramp(time - startsAt, endsAt - startsAt);
  const focus = active >= 0 ? cue.tokens[offset + active] : cue;
  const phase = ramp(time - focus.start, focus.end - focus.start);
  const progress = motion ? clamp((time - focus.start) / (focus.end - focus.start)) : 1;
  const css = (c) => (c?.startsWith("&H") ? "#" + c.slice(-3, -1) + c.slice(-5, -3) + c.slice(-7, -5) : c);
  const accent = css(s.highlight_color),
    base = css(s.base_color);
  ctx.save();
  ctx.scale(canvas.width / W, canvas.height / H);
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.textBaseline = "alphabetic";
  const units = 1080 / (media.designEdge || Math.min(media.width, media.height));
  const baseSize = clamp(s.font_size * units, 18, media.thumbnail ? 235 : 125);
  let size = baseSize;
  const relativeSizes = styles.map(({ font_size }) =>
    font_size == null ? 1 : clamp(font_size * units, 8, 320) / baseSize,
  );
  const wordSize = (i) => size * (relativeSizes[i] ?? 1);
  function font(i) {
    const family = styles[i]?.font || s.font;
    const weight = styles[i]?.weight ?? (id === 17 && i === 0 ? 900 : s.weight || 650);
    const fallback = animated
      ? '"Noto Sans Tamil","Tamil Sangam MN",sans-serif'
      : '"' + (family === "Georgia" ? "Tamil MN" : "Tamil Sangam MN") + '","Noto Sans Tamil",sans-serif';
    return weight + " " + wordSize(i) + 'px "' + family + '",' + fallback;
  }
  const manual = tokens.length === original.length ? cue.text.trim().split("\n") : [];
  let rows, gap, width, widths;
  // Measure complete shaped words. Evaluate all legal two-line breaks before scaling.
  for (;;) {
    ctx.font = font();
    gap = ctx.measureText(" ").width + size * 0.09;
    widths = tokens.map((word, i) => {
      ctx.font = font(i);
      const m = ctx.measureText(word);
      return Math.max(m.width, m.actualBoundingBoxLeft + m.actualBoundingBoxRight);
    });
    if (key === "beast_bounce") gap = Math.max(gap, Math.max(...widths) * 0.1 + size * 0.18);
    if (key === "box_highlight") gap = Math.max(gap, size * 0.42);
    width = (a, b) => widths.slice(a, b).reduce((u, v) => u + v, 0) + (b - a - 1) * gap;
    let split = 0;
    if (manual.length === 2) split = manual[0].trim().split(/\s+/).length;
    if (split && size < 32 && Math.max(width(0, split), width(split, tokens.length)) > maxWidth) split = 0;
    const grouped = key === "karaoke_glow" && tokens.length <= 10;
    if (!split && grouped && tokens.length > 5) {
      const n = tokens.length;
      for (let i = Math.max(3, n - 5); i <= Math.min(5, n - 3); i++) {
        if (!split || Math.max(width(0, i), width(i, n)) < Math.max(width(0, split), width(split, n)))
          split = i;
      }
    }
    if (
      !split &&
      !grouped &&
      (width(0, tokens.length) > maxWidth || ([9, 19, 27].includes(id) && tokens.length > 2))
    ) {
      let best = Infinity;
      for (let i = 1; i < tokens.length; i++) {
        const a = width(0, i),
          b = width(i, tokens.length);
        const score =
          Math.max(a, b) + (/\d$/.test(tokens[i - 1]) && /^(kg|km|ml|GB|fps|%)/i.test(tokens[i]) ? 90 : 0);
        if (score < best) {
          best = score;
          split = i;
        }
      }
    }
    rows = split
      ? [
          [0, split],
          [split, tokens.length],
        ]
      : [[0, tokens.length]];
    if (Math.max(...rows.map((r) => width(...r))) <= maxWidth || size < 3) break;
    size *= 0.93;
  }
  const leading = clamp(s.leading ?? 1.55, 1.4, 2.2);
  const line = size * leading;
  const rowSizes = rows.map(([a, b]) => size * Math.max(1, ...relativeSizes.slice(a, b)));
  const blockW = Math.min(
    safe - 40,
    Math.max(...rows.map((r) => width(...r))) + (id === 19 || id === 9 ? 100 : 0) + 80,
  );
  const blockH = rowSizes.reduce((h, px) => h + px * leading, 32);
  const x = clamp(W * (s.x ?? 0.5) - blockW / 2, (W - safe) / 2 + 12, (W + safe) / 2 - blockW - 12);
  const iconSize = clamp(size * 1.6 * (s.emojiScale ?? 1), 45, Math.min(190, H * 0.19));
  const reserve = emoji ? iconSize * 1.25 + 18 : 0;
  const below = s.emojiPosition === "below";
  const y = clamp(
    H * (1 - s.margin_pct) - blockH,
    36 + (below ? 0 : reserve),
    H - blockH - 36 - (below ? reserve : 0),
  );
  if (motion && enter < 1 && key !== "karaoke_glow") {
    const cx = x + blockW / 2,
      cy = y + blockH / 2;
    const scale =
      s.entrance === "pop"
        ? 1 - 0.23 * (1 - enter)
        : s.entrance === "bounce"
          ? 1 - 0.1 * Math.cos(enter * 2 * Math.PI) * (1 - enter)
          : 1;
    if (s.entrance === "fade") ctx.globalAlpha = 0.2 + enter * 0.8;
    ctx.translate(cx, cy + (s.entrance === "rise" ? 26 * (1 - enter) : 0));
    ctx.scale(scale, scale);
    ctx.translate(-cx, -cy);
  }
  const words = [];
  let top = y + 16;
  rows.forEach(([a, b], row) => {
    const w = width(a, b);
    const align = id === 19 ? (row ? "right" : "left") : s.align;
    let left = align === "left" ? x + 40 : align === "right" ? x + blockW - 40 - w : x + (blockW - w) / 2;
    if (id === 9) left += row ? 25 : -25;
    const centerY = top + (rowSizes[row] * leading) / 2;
    for (let i = a; i < b; i++) {
      // Move after line breaking. Offsets never take up space in another word's slot.
      const style = styles[i],
        px = wordSize(i),
        w = widths[i];
      const pad = px * 0.75;
      const leftX = style.x == null ? left : W * style.x - w / 2;
      const midY = style.margin_pct == null ? centerY : H * (1 - style.margin_pct) - pad;
      const wx = clamp(leftX + (style.offsetX || 0) * units, 8, W - w - 8);
      const wy = clamp(midY + (style.offsetY || 0) * units, pad, H - pad);
      words.push({ i, x: wx, w, y: wy, row, size: px, left, centerY, leftX, midY });
      left += widths[i] + gap;
    }
    top += rowSizes[row] * leading;
  });
  const current = words[active] || { x: x + 34, w: blockW - 68, y: y + blockH / 2, row: 0 };
  const previous = words[active - 1];
  const prev = previous?.row === current.row ? previous : current;
  const mix = (a, b) => a + (b - a) * phase;
  const ax = mix(prev.x, current.x),
    ay = mix(prev.y, current.y),
    aw = mix(prev.w, current.w);
  const lit = active >= 0 || !timed;
  function box(l, t, w, h, r, c, alpha = 1, border = "") {
    if (w <= 0 || h <= 0) return;
    ctx.save();
    ctx.globalAlpha *= alpha;
    ctx.fillStyle = c;
    ctx.beginPath();
    ctx.roundRect(l, t, w, h, Math.max(0, r));
    ctx.fill();
    if (border) {
      ctx.lineWidth = 2;
      ctx.strokeStyle = border;
      ctx.stroke();
    }
    ctx.restore();
  }
  function path(pts, c, thick = 4) {
    ctx.beginPath();
    ctx.strokeStyle = c;
    ctx.lineWidth = thick;
    pts.forEach(([a, b], i) => (i ? ctx.lineTo(a, b) : ctx.moveTo(a, b)));
    ctx.stroke();
  }
  function gradient(a, b, c, d, from, to) {
    const g = ctx.createLinearGradient(a, b, c, d);
    g.addColorStop(0, from);
    g.addColorStop(1, to);
    return g;
  }
  const radius = s.radius ?? 12;
  const background = s.background || "#141820";
  const alpha = s.opacity ?? 0.8;
  if (id === 12) {
    const shade = gradient(0, y - 15, 0, y + blockH + 12, "#090b12b0", "#060810f5");
    box(x, y - 4, blockW, blockH + 10, radius, shade, alpha);
  }
  if ([1, 3, 6, 7, 14, 18, 21, 23, 25, 26, 29, 30].includes(id)) {
    ctx.save();
    if (id === 26) {
      ctx.shadowColor = "#000";
      ctx.shadowBlur = (24 * canvas.width) / W;
    }
    box(x, y, blockW, blockH, radius, background, alpha, id === 3 ? "#b6c8d9" : id === 25 ? "#315da1" : "");
    // Keep the same contrast when a word is dragged beyond its line's panel.
    for (const word of words) {
      const h = word.size * 1.35;
      if (
        (word.x !== word.left || word.y !== word.centerY) &&
        (word.x < x || word.x + word.w > x + blockW || word.y - h / 2 < y || word.y + h / 2 > y + blockH)
      )
        box(word.x - 8, word.y - h / 2, word.w + 16, h, radius, background, alpha);
    }
    ctx.restore();
  }
  if (id === 7) {
    for (let k = 15; k < blockW - 5; k += 22)
      path(
        [
          [x + k, y + 5],
          [x + k, y + blockH - 5],
        ],
        "#ffffff14",
        1,
      );
    for (let k = 15; k < blockH - 5; k += 22)
      path(
        [
          [x + 5, y + k],
          [x + blockW - 5, y + k],
        ],
        "#ffffff14",
        1,
      );
    box(x + 13, ay - line * 0.37, 6, line * 0.74, 2, accent);
  }
  if (id === 9)
    for (let k = 0; k < 3; k++) {
      const h = size * (0.23 + 0.14 * k) * clamp(enter * 2 - k * 0.3);
      box(x + 6 + k * 9, ay - h / 2, 5, h, 3, accent);
    }
  if (id === 11) {
    box(
      x - 16,
      y - 24,
      blockW + 32,
      blockH + 52,
      18,
      gradient(0, y - 24, 0, y + blockH, "#00000000", "#000000ad"),
    );
  }
  if ([11, 34].includes(id)) ctx.globalAlpha *= 0.25 + 0.75 * enter;
  if (id === 12) box(x + blockW * (0.5 - 0.4 * enter), y + blockH - 8, blockW * 0.8 * enter, 3, 2, accent);
  if (id === 13 || id === 17) box(x + 16, y + 10, id === 17 ? 3 : 7, (blockH - 20) * enter, 2, accent);
  if (id === 14) box(x + 13, ay - 6, 12, 12, 1, accent);
  if (id === 19) box(x + 8, y + blockH / 2, 31, 4, 2, accent);
  if (id === 25) {
    ctx.save();
    ctx.translate(x + 19, ay);
    ctx.rotate(Math.PI / 4);
    box(-6, -6, 12, 12, 1, accent);
    ctx.restore();
  }
  if (id === 29) {
    const points = [],
      count = Math.ceil((blockW - 56) * (motion ? (time - cue.start) / (cue.end - cue.start) : 1));
    for (let n = 0; n <= count; n += 3) points.push([x + 28 + n, y + blockH - 10 + 4 * Math.sin(n * 0.09)]);
    path(points, accent, 3);
  }
  if (id === 30) {
    box(x - 4, ay - line / 2, 18, line * 0.75, 2, accent);
    path(
      [
        [x - 3, ay - line / 2],
        [x + 5, ay - line / 2 - 7],
        [x + 5, ay - line / 2],
      ],
      accent,
      5,
    );
  }
  if (id === 15 || id === 27)
    rows.forEach(([a, b], row) => {
      const w = width(a, b) + 38,
        h = rowSizes[row] * leading * 0.95;
      ctx.save();
      ctx.translate(words[a].left - 19 + w / 2, words[a].centerY);
      if (id === 27) {
        ctx.rotate((row ? 1 : -1) * (0.015 + 0.025 * (1 - enter)));
        ctx.shadowColor = "#0008";
        ctx.shadowBlur = (8 * canvas.width) / W;
      }
      box(-w / 2, -h / 2, w * (id === 15 ? 0.5 + 0.5 * enter : 1), h, radius, background, alpha);
      ctx.restore();
    });
  // A translated or static cue needs a backing under every line. A single
  // centered highlight would sit between rows and leave dark type unprotected.
  const highlights = timed
    ? lit
      ? [{ ax, ay, aw, size: mix(prev.size, current.size) }]
      : []
    : rows.flatMap(([a, b], row) => {
        const items = words.slice(a, b);
        if (items.some((w) => w.x !== w.left || w.y !== w.centerY))
          return items.map((w) => ({ ax: w.x, ay: w.y, aw: w.w, size: w.size }));
        return [{ ax: words[a].x, ay: words[a].y, aw: width(a, b), size: rowSizes[row] }];
      });
  for (const { ax, ay, aw, size } of highlights) {
    const line = size * leading;
    const cx = ax + aw / 2;
    if (id === 1) box(ax, ay + line * 0.41, aw, 5, 3, accent);
    if (id === 3 && (timed || ay === words[0].y)) box(cx - 6, y + blockH - 12, 12, 12, 6, accent);
    if (id === 4)
      for (const dx of [-1, 1])
        for (const dy of [-1, 1]) {
          const l = cx + dx * (aw / 2 + 7 + 6 * (1 - phase)),
            t = ay + dy * size * 0.64;
          path(
            [
              [l - dx * 13, t],
              [l, t],
              [l, t - dy * 12],
            ],
            accent,
            3,
          );
        }
    if (id === 6)
      path(
        [
          [cx - 9, ay + line * 0.51],
          [cx + 10, ay + line * 0.39],
        ],
        accent,
        6,
      );
    if (id === 8) {
      ctx.save();
      ctx.shadowColor = accent;
      ctx.shadowBlur = (22 * canvas.width) / W;
      box(ax - 8, ay - size * 0.53, aw + 16, size * 1.06, 34, accent, 0.5 + 0.3 * (1 - phase));
      ctx.restore();
    }
    if (id === 10) {
      ctx.beginPath();
      ctx.ellipse(cx, ay, aw * 0.5 + 19, size * 0.71, 0, 0, Math.PI * 2);
      ctx.fillStyle = "#282050";
      ctx.fill();
      ctx.strokeStyle = accent;
      ctx.lineWidth = 2 * phase + 0.01;
      ctx.stroke();
    }
    if (id === 18) box(ax - 8, ay - size * 0.59, aw + 16, size * 1.18, 9, "#240c21", phase);
    if (id === 21)
      for (let i = 0; i < 4; i++)
        path(
          [
            [ax, ay + size * (i - 1.5) * 0.18],
            [ax + aw * progress, ay + size * (i - 1.8) * 0.18],
          ],
          accent,
          size * 0.3,
        );
    if (id === 23)
      for (const k of [0, 6])
        path(
          [
            [ax, ay + size * 0.55 + k],
            [cx, ay + size * 0.6 + k],
            [ax + aw * phase, ay + size * 0.53 + k],
          ],
          accent,
          3,
        );
    if (id === 26) box(ax, ay + size * 0.48 - size * 0.36 * phase, aw, size * 0.36 * phase, 4, accent, 0.85);
    if (id === 28 || id === 35) {
      const l = timed ? current.x : ax;
      const w = timed ? current.w : aw;
      const bleed = 10 + (1 - phase) * 8;
      box(l - bleed, ay - size * 0.64, w + 2 * bleed, size * 1.28, id === 28 ? size : 8, accent);
    }
    if (key === "box_highlight") {
      // Ease along a line, snap across line breaks. No highlight during a pause.
      const pad = size * 0.17;
      box(ax - pad, ay - size * 0.61, aw + pad * 2, size * 1.22, radius, accent, alpha);
    }
  }
  const typed =
    key === "typewriter_reveal" && motion
      ? typewriter(tokens, timed ? cue.tokens.slice(offset, endIndex) : null, time, cue, speed)
      : null;
  const elapsed = (time - startsAt) * speed;
  const pixels = canvas.width / W;
  const age = (time - focus.start) * speed;
  const span = (focus.end - focus.start) * speed;
  // Each frame is a pure function of media time, including seek, reverse scrubbing
  // and resumed export batches. No random numbers or independently running clocks.
  function animatedWord({ i, w, size }, custom, hot) {
    const line = size * leading;
    const index = offset + i;
    const emphasized = custom.emphasize ?? (s.autoEmphasis && hints.matches.includes(index));
    const high = css(custom.highlight_color) || accent;
    const text = typed ? typed.visible[i] : tokens[i];
    const selected = timed && hot && s.activeColor;
    let color = css(custom.base_color) || base;
    if ((emphasized || selected) && key !== "shake_glitch" && key !== "box_highlight") color = high;
    let zoom = 1;
    const baseline = size * 0.32;
    const split = key === "shake_glitch" && emphasized && hot && power > 0;
    const glitch = split ? 1 - clamp(age / Math.min(0.185, span)) : 0;
    const glowing = key === "neon_sign" || (key === "karaoke_glow" && selected);
    if (key === "hormozi_pop" && hot) zoom = 1 - 0.2 * (1 - phase) * power;
    if (key === "beast_bounce" && hot && power) {
      const t = clamp(age / Math.min(0.24, span));
      zoom = 1 + 0.2 * Math.sin(Math.PI * t) ** 2 * power;
    }
    if (key === "gradient_pop") {
      if (hot) {
        const tilt = (index % 2 ? -1 : 1) * (1 - phase) * power;
        ctx.rotate((tilt * Math.PI) / 60);
        zoom = 1 - 0.2 * (1 - phase) * power;
      }
      color = gradient(-w / 2, -size * 0.3, w / 2, size * 0.3, color, high);
    }
    if (key === "neon_sign") {
      color = (timed ? hot : index % 2 === 1) ? high : color;
      // One brief ignition dip, then a steady tube of light.
      if (power && elapsed < 0.19)
        ctx.globalAlpha *=
          1 -
          Math.min(1, power) * (elapsed < 0.04 ? 0.62 : elapsed < 0.085 ? 0.1 : elapsed < 0.13 ? 0.5 : 0.15);
    }
    if (key === "minimal_fade" && power) {
      const t = clamp(elapsed / Math.min(0.15, (endsAt - startsAt) * speed * 0.6));
      ctx.globalAlpha *= t;
      ctx.translate(0, 10 * (1 - ease(t)) * power);
    }
    if (key === "slide_up_mask" && power) {
      if (timed && time < cue.tokens[index].start) return;
      if (hot && phase < 1) {
        ctx.beginPath();
        ctx.rect(-w / 2 - gap / 2, -line / 2, w + gap, line);
        ctx.clip();
        ctx.translate(0, line * (1 - phase));
      }
    }
    if (glitch) {
      const shake = size * 0.085 * glitch * power;
      ctx.translate(shake * Math.cos(age * 145), shake * 0.45 * Math.sin(age * 187));
    }
    if (hot && custom.scale && key !== "karaoke_glow")
      zoom *= 1 + (clamp(custom.scale / 100, 0.7, 1.35) - 1) * power;
    ctx.scale(zoom, zoom);
    if (typed) {
      ctx.textAlign = "left";
      ctx.translate(-w / 2, 0);
      if (typed.cursor === i && typed.blink)
        box(ctx.measureText(text).width + size * 0.03, -size * 0.46, size * 0.055, size * 0.99, 1, high);
      if (!text) return;
    }
    if (glitch) {
      const dx = size * 0.105 * power * Math.sqrt(glitch);
      ctx.fillStyle = high;
      ctx.fillText(text, -dx, baseline + dx * 0.24);
      ctx.fillStyle = "#02F9FF";
      ctx.fillText(text, dx, baseline - dx * 0.24);
    }
    if (s.shadow) {
      ctx.shadowColor = "#000c";
      ctx.shadowBlur = s.shadow * pixels;
      ctx.shadowOffsetY = (key === "beast_bounce" ? size * 0.105 : 2.5) * pixels;
    }
    if (s.stroke) {
      ctx.lineWidth = Math.min(s.stroke, size * 0.115) * 2;
      ctx.strokeStyle = key === "gradient_pop" ? "#fff" : "#000";
      ctx.strokeText(text, 0, baseline);
      ctx.shadowColor = "transparent";
    }
    ctx.fillStyle = color;
    if (glowing) {
      // Keep a dark edge under the halo on bright footage.
      ctx.strokeStyle = "#100b2390";
      ctx.lineWidth = size * 0.046;
      ctx.strokeText(text, 0, baseline);
      ctx.shadowOffsetY = 0;
      ctx.shadowColor = color;
      ctx.shadowBlur = size * 0.28 * pixels;
      ctx.fillText(text, 0, baseline);
      ctx.shadowBlur = size * 0.075 * pixels;
    }
    ctx.fillText(text, 0, baseline);
  }
  for (const word of words) {
    const { i, w, size } = word,
      line = size * leading,
      hot = active === i || !timed;
    const custom = styles[i];
    ctx.save();
    ctx.font = font(i);
    ctx.textAlign = "center";
    const lift = id === 22 && hot && motion ? Math.sin(phase * Math.PI) * 4 * power : 0;
    ctx.translate(word.x + w / 2, word.y - lift + (id === 13 ? (1 - enter) * 9 : 0));
    if (animated) {
      animatedWord(word, custom, hot);
      ctx.restore();
      continue;
    }
    if (id === 13) {
      ctx.beginPath();
      ctx.rect(-w / 2 - 10, -line / 2, w + 20, line * (0.5 + 0.5 * enter));
      ctx.clip();
    }
    const zoom = hot
      ? clamp((custom.scale ?? (id === 31 ? 118 : id === 32 ? 125 : id === 8 ? 103 : 100)) / 100, 0.7, 1.35)
      : 1;
    const scale = 1 + (zoom - 1) * power;
    ctx.scale(Math.min(scale, 1 + (gap - 2) / Math.max(w, 1)), Math.min(1.15, scale));
    const baseline = size * 0.32;
    const text = tokens[i];
    let color = css(custom.base_color) || base;
    const high = css(custom.highlight_color) || accent;
    if (id === 16) ctx.globalAlpha *= 0.65 + 0.35 * enter;
    if ((id === 28 || id === 35) && hot) color = "#21162c";
    const emphasis = custom.emphasize ?? (s.autoEmphasis && hints.matches.includes(i + offset));
    const colorize = emphasis || (s.activeColor && timed && hot);
    if ((hot && [31, 32].includes(id)) || colorize) color = high;
    if (id === 24) {
      ctx.fillStyle = high;
      ctx.fillText(text, 4 + 5 * (1 - enter), baseline + 5);
    }
    if (id === 2 && hot) {
      ctx.strokeStyle = gradient(-w / 2, 0, w / 2, 0, accent, "#6dffbf");
      ctx.lineWidth = 9;
      ctx.globalAlpha = 1 - 0.55 * progress;
      ctx.strokeText(text, 0, baseline);
      ctx.globalAlpha = 1;
    }
    if (s.stroke && !([28, 35].includes(id) && hot)) {
      ctx.lineWidth = s.stroke * 2;
      ctx.strokeStyle = "#10121ce8";
      ctx.strokeText(text, 0, baseline);
    }
    if (s.shadow) {
      ctx.shadowBlur = (s.shadow * canvas.width) / W;
      ctx.shadowColor = "#000c";
    }
    if (colorize) {
      ctx.strokeStyle = "#090b15";
      ctx.lineWidth = Math.max(4, size * 0.085);
      ctx.strokeText(text, 0, baseline);
    }
    ctx.fillStyle = color;
    ctx.fillText(text, 0, baseline);
    if ([5, 33].includes(id)) {
      const amt = !timed ? progress : time >= cue.tokens[offset + i].end ? 1 : hot ? progress : 0;
      if (amt > 0) {
        ctx.beginPath();
        ctx.rect(-w / 2 - 3, -line / 2, (w + 6) * amt, line);
        ctx.clip();
        ctx.fillStyle = id === 5 ? gradient(-w / 2, 0, w / 2, 0, high, "#dab3ff") : high;
        ctx.fillText(text, 0, baseline);
      }
    }
    ctx.restore();
  }
  if (emoji) {
    ctx.save();
    const action = motion ? (s.emojiMotion ?? "pop") : "still";
    const t = (time - cue.start) * speed;
    const wave = Math.sin(t * 5);
    const scale = action === "pop" ? 1 - 0.34 * Math.exp(-10 * t) * Math.cos(17 * t) : 1;
    ctx.translate(
      x + blockW / 2,
      (below ? y + blockH + reserve / 2 : y - reserve / 2) +
        (action === "float" ? wave * iconSize * 0.08 : 0),
    );
    if (action === "swing") ctx.rotate(wave * 0.2);
    ctx.scale(scale, scale);
    ctx.font = iconSize + 'px "Apple Color Emoji","Noto Color Emoji","Segoe UI Emoji",sans-serif';
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#ffffff";
    ctx.shadowColor = "#050611aa";
    ctx.shadowBlur = (8 * canvas.width) / W;
    ctx.shadowOffsetY = (5 * canvas.height) / H;
    ctx.fillText(emoji, 0, 0, iconSize * 1.3);
    ctx.restore();
  }
  ctx.restore();
  return {
    id: cue.id,
    preset: key,
    active: playing,
    emoji,
    lines: rows.map(([a, b]) => tokens.slice(a, b).join(" ")),
    words: words
      .filter(
        ({ i }) =>
          (!typed || typed.visible[i]) &&
          !(key === "slide_up_mask" && power && timed && time < cue.tokens[offset + i].start),
      )
      .map(({ i, x, y, w, size, leftX, midY }) => ({
        index: offset + i,
        text: original[offset + i],
        left: x / W,
        top: (y - size * 0.63) / H,
        width: w / W,
        height: (size * 1.26) / H,
        // Keep saved drag offsets at the edge, even when released outside the video.
        minX: Math.ceil((8 - leftX) / units),
        maxX: Math.floor((W - w - 8 - leftX) / units),
        minY: Math.ceil((size * 0.75 - midY) / units),
        maxY: Math.floor((H - size * 0.75 - midY) / units),
      })),
    dense: size < 32,
    bounds: [x / W, y / H, blockW / W, blockH / H],
  };
}
