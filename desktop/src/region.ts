import type { Region } from "./engine";

export type FrameSize = { width: number; height: number };
export type Point = [x: number, y: number];
export type Edge = "n" | "s" | "e" | "w" | "ne" | "nw" | "se" | "sw";

export const edges: Edge[] = ["n", "s", "e", "w", "ne", "nw", "se", "sw"];
export const clamp = (value: number, lower: number, upper: number) =>
  Math.max(lower, Math.min(upper, value));

export function fullRegion({ width, height }: FrameSize): Region {
  return [0, 0, width, height];
}

export function lowerRegion({ width, height }: FrameSize): Region {
  const left = Math.round(width * 0.06);
  const top = Math.min(height - 1, Math.round(height * 0.76));
  return [left, top, Math.max(left + 1, Math.round(width * 0.94)),
    Math.max(top + 1, Math.round(height * 0.98))];
}

export function upperRegion(size: FrameSize): Region {
  const [left, top, right, bottom] = lowerRegion(size);
  return [left, size.height - bottom, right, size.height - top];
}

export function validRegion([left, top, right, bottom]: Region, { width, height }: FrameSize) {
  return [left, top, right, bottom].every(Number.isInteger)
    && 0 <= left && left < right && right <= width && 0 <= top && top < bottom && bottom <= height;
}

export function regionBetween([firstX, firstY]: Point, [nextX, nextY]: Point): Region {
  return [Math.min(firstX, nextX), Math.min(firstY, nextY),
    Math.max(firstX, nextX), Math.max(firstY, nextY)];
}

export function moveRegion([left, top, right, bottom]: Region, [dx, dy]: Point, { width, height }: FrameSize): Region {
  const x = clamp(dx, -left, width - right);
  const y = clamp(dy, -top, height - bottom);
  return [left + x, top + y, right + x, bottom + y];
}

export function resizeRegion(
  [left, top, right, bottom]: Region, edge: Edge, [dx, dy]: Point, { width, height }: FrameSize,
): Region {
  return [
    edge.includes("w") ? clamp(left + dx, 0, right - 1) : left,
    edge.includes("n") ? clamp(top + dy, 0, bottom - 1) : top,
    edge.includes("e") ? clamp(right + dx, left + 1, width) : right,
    edge.includes("s") ? clamp(bottom + dy, top + 1, height) : bottom,
  ];
}
