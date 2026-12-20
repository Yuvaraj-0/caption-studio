import type { Plan, PresetId } from "@shared/types";
export type PaintedWord = {
  index: number;
  text: string;
  left: number;
  top: number;
  width: number;
  height: number;
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
};
export function paint(
  canvas: HTMLCanvasElement,
  plan: Plan,
  time: number,
  registry: object,
): null | {
  id: string;
  preset: PresetId;
  active: number;
  lines: string[];
  dense: boolean;
  bounds: number[];
  words: PaintedWord[];
};

export function suggestion(text: string): { emoji: string; matches: number[] };
