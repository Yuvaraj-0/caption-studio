import type { CaptionSettings, Cue, Plan, Project, StyleOverrides, WordStyle } from "@shared/types";

type Style = Partial<CaptionSettings>;

export function wordOverride(plan: Plan, cue: Cue, index: number): WordStyle {
  const token = cue.tokens[index];
  return {
    ...(!cue.ignoreSharedStyles && token && plan.overrides?.per_word?.[token.id]),
    ...cue.wordStyles?.[index],
  };
}

export function resetWord(plan: Plan, cue: Cue, index: number): Cue {
  const edited = { ...cue };
  const words = { ...cue.wordStyles };
  const shared = cue.ignoreSharedStyles ? undefined : plan.overrides;
  // Legacy token IDs may be shared by several tracks. Detach just this cue.
  if (cue.tokens[index] && shared?.per_word?.[cue.tokens[index].id]) {
    edited.ignoreSharedStyles = true;
    edited.style = { ...shared.per_segment?.[cue.id], ...cue.style };
    cue.tokens.forEach((token, i) => {
      if (shared.per_word?.[token.id]) words[i] = wordOverride(plan, cue, i);
    });
  }
  const emphasize = words[index]?.emphasize;
  if (emphasize === undefined) delete words[index];
  else words[index] = { emphasize };
  if (Object.keys(words).length) edited.wordStyles = words;
  else delete edited.wordStyles;
  return edited;
}

// Match the order used by paint(), including older project-level overrides.
export function selectedStyle(plan: Plan, cue?: Cue, word?: number): CaptionSettings {
  if (!cue) return plan.settings;
  const shared = cue.ignoreSharedStyles ? undefined : plan.overrides;
  const selected = { ...plan.settings, ...shared?.per_segment?.[cue.id], ...cue.style };
  if (word === undefined) return selected;
  // Positions and keyword marks must never be promoted to a full-video style.
  const { offsetX, offsetY, emphasize, x, margin_pct, ...type } = wordOverride(plan, cue, word);
  return { ...selected, ...type };
}

function inherit(cue: Cue, overrides: StyleOverrides, patch: Style): Cue {
  // A preset replaces the design. A single slider or effect only replaces its own fields.
  const conflicts = (key: string) => key !== "emphasize" && (!!patch.preset || Object.hasOwn(patch, key));
  const shared = cue.ignoreSharedStyles ? undefined : overrides;
  const sharedCue = shared?.per_segment?.[cue.id];
  const sharedWords = shared?.per_word;
  const affected = (s?: Style) => s && Object.keys(s).some(conflicts);
  const detach = affected(sharedCue) || (sharedWords && cue.tokens.some((t) => affected(sharedWords[t.id])));
  if (!detach && !affected(cue.style) && !Object.values(cue.wordStyles ?? {}).some(affected)) return cue;

  // A segment ID or word ID can also be in a translation. Keep the shared maps
  // intact and carry forward any unaffected properties on this track only.
  const keep = (s: Style) => Object.fromEntries(Object.entries(s).filter(([k]) => !conflicts(k)));
  const next = { ...cue, style: keep({ ...(detach && sharedCue), ...cue.style }) };
  const words = { ...cue.wordStyles };
  if (detach) {
    next.ignoreSharedStyles = true;
    cue.tokens.forEach((t, i) => {
      if (sharedWords?.[t.id]) words[i] = { ...sharedWords[t.id], ...words[i] };
    });
  }
  for (const key of Object.keys(words)) {
    const style = keep(words[+key]);
    if (Object.keys(style).length) words[+key] = style;
    else delete words[+key];
  }
  if (Object.keys(words).length) next.wordStyles = words;
  else delete next.wordStyles;
  return next;
}

export function videoStyle(
  project: Project,
  settings: CaptionSettings,
  patch: Style = settings,
): Partial<Project> | null {
  const current = project.caption_settings;
  const lang = current.language_mode;
  const cues = project.tracks[lang];
  const next = cues.map((c) => inherit(c, project.style_overrides, patch));
  const changed = next.some((c, i) => c !== cues[i]);
  // Pressing Apply after clicking a Video tile should not consume an extra Undo.
  if (!changed && JSON.stringify(current) === JSON.stringify(settings)) return null;
  return {
    caption_settings: settings,
    styles: { ...project.styles, [lang]: settings },
    ...(changed && { tracks: { ...project.tracks, [lang]: next } }),
  };
}
