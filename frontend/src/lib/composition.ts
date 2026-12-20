import type { MediaInfo, OutputOptions } from "@shared/types";

export function composition(media: MediaInfo, options: OutputOptions = {}): MediaInfo {
  const { width, height } = media,
    designEdge = Math.min(width, height);
  const ratio = options.ratio ?? "source";
  const [x, y] = ratio === "source" ? [width, height] : ratio.split(":").map(Number);
  const edge = options.resolution || designEdge;
  const scale = (n: number) => Math.max(2, 2 * Math.round((n * edge) / Math.min(x, y) / 2));
  const changed = ratio !== "source" || !!options.resolution;
  return {
    ...media,
    width: changed ? scale(x) : width,
    height: changed ? scale(y) : height,
    designEdge,
    fps: options.fps || media.fps,
  };
}
