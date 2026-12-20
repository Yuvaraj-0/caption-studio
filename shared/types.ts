import data from "./presets.json";
import formats from "./formats.json";
export interface OutputOptions {
  ratio?: keyof typeof formats;
  fit?: "contain" | "cover";
  resolution?: number;
  fps?: number;
  focusX?: number;
  focusY?: number;
  background?: string;
}
export type PresetId = keyof typeof data.presets;
export type LanguageMode = "tamil" | "tanglish" | "english";
export const registry = data.presets;
// Keep the same settings in the picker, hover preview and applied style.
export function selectStyle(preset: PresetId, previous: PresetId): Partial<CaptionSettings> {
  const style = registry[preset];
  const animated = style.category === "Animated";
  const restore = !animated && registry[previous].category === "Animated";
  return {
    ...(restore ? { caps: false, activeColor: false, autoEmphasis: false, shadow: 0 } : {}),
    ...(animated ? { entrance: "preset" as const } : {}),
    ...(preset === "karaoke_glow" ? { pageWords: 0 } : {}),
    ...style,
    preset,
  };
}
export type Engine = "accurate" | "fast" | "kili" | "parakeet" | "flex" | "sarvam";
export interface CaptionSettings {
  language_mode: LanguageMode;
  preset: PresetId;
  font: string;
  font_size: number;
  margin_pct: number;
  base_color: string;
  highlight_color: string;
  weight?: number;
  background?: string;
  opacity?: number;
  stroke?: number;
  shadow?: number;
  speed?: number;
  intensity?: number;
  radius?: number;
  leading?: number;
  align?: string;
  safeWidth?: number;
  x?: number;
  reduceMotion?: boolean;
  scale?: number;
  entrance?: "preset" | "pop" | "rise" | "fade" | "bounce";
  emojiMotion?: "still" | "pop" | "float" | "swing";
  emojiPosition?: "above" | "below";
  emojiScale?: number;
  autoEmoji?: boolean;
  autoEmphasis?: boolean;
  activeColor?: boolean;
  caps?: boolean;
  pageWords?: number;
  emphasize?: boolean;
}
// Relative to the word's shaped position, in pixels at the source resolution.
export interface WordStyle extends Partial<CaptionSettings> {
  offsetX?: number;
  offsetY?: number;
}
export interface Span {
  start: number;
  end: number;
}
export interface Token extends Span {
  id: string;
  text: string;
  spoken?: string[];
}
export interface Cue extends Token {
  emoji?: string;
  // Legacy overrides use IDs shared across languages. Detach only the edited cue.
  ignoreSharedStyles?: boolean;
  tokens: Token[];
  timing: "provider" | "manual" | "phrase-only" | "estimated" | "aligned";
  style: Partial<CaptionSettings>;
  wordStyles?: Record<number, WordStyle>;
  refs: string[];
  review: string[];
  locked: boolean;
}
export interface MediaInfo {
  designEdge?: number;
  checksum?: string;
  width: number;
  height: number;
  duration: number;
  fps: number;
  path: string;
}
export interface StyleOverrides {
  per_segment?: Record<string, Partial<CaptionSettings>>;
  per_word?: Record<string, WordStyle>;
}
export interface Plan {
  output?: OutputOptions;
  media: MediaInfo;
  cues: Cue[];
  settings: CaptionSettings;
  overrides?: StyleOverrides;
}
export interface Project {
  export_settings?: OutputOptions;
  project_id: string;
  project_name: string;
  revision: number;
  media: MediaInfo;
  source_track: LanguageMode;
  caption_settings: CaptionSettings;
  styles: Record<LanguageMode, CaptionSettings>;
  tracks: Record<LanguageMode, Cue[]>;
  style_overrides: StyleOverrides;
  original: { model: string; words: { id: string; word: string }[] };
  analysis: {
    waveform?: number[];
    issues?: (Span & { reason: string })[];
    engine?: string;
    mode?: string;
    word_sync?: {
      enabled: boolean;
      warning?: string;
      tracks?: Partial<Record<LanguageMode, { words: number; repaired: number; unresolved: number }>>;
    };
    pcm_sha256?: string;
    crosscheck_windows?: number;
    corrections?: { refs: string[]; before: string; after: string; reason: string }[];
    reused?: { name: string; revision: number; tracks: string[] };
  };
  glossary: Record<string, string>;
  favorites: string[];
  custom_presets: { name: string; settings: CaptionSettings }[];
}
export interface JobRecord {
  id: string;
  project_id: string;
  status: string;
  message: string;
  progress: number;
  result?: {
    file?: string;
    patches?: Partial<Record<LanguageMode, Pick<Cue, "id" | "tokens">[]>>;
    unresolved?: number;
  };
  error?: string;
}
