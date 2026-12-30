/**
 * The boxes that cover the number on an ID (ADR-0162), in shares of the picture (0 to 1), so the
 * same box fits the preview and the full-size photo. They are painted into the photo before it
 * leaves this computer: what is under them is gone, not hidden.
 */
export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

export const SMALLEST = 0.02;
const STEP = 0.01;

const inside = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

/** A box kept inside the picture and never too small to see. */
export function within(box: Box): Box {
  const width = inside(box.width, SMALLEST, 1);
  const height = inside(box.height, SMALLEST, 1);
  return { x: inside(box.x, 0, 1 - width), y: inside(box.y, 0, 1 - height), width, height };
}

/** The box between where a drag began and where it is; null while it is only a click. */
export function between(from: { x: number; y: number }, to: { x: number; y: number }): Box | null {
  const width = Math.abs(to.x - from.x);
  const height = Math.abs(to.y - from.y);
  if (width < SMALLEST && height < SMALLEST) return null;
  return within({ x: Math.min(from.x, to.x), y: Math.min(from.y, to.y), width, height });
}

/** A new box for someone who uses the keyboard: across the middle, where a number often is. */
export function firstBox(count: number): Box {
  return within({ x: 0.3, y: 0.55 + 0.12 * count, width: 0.4, height: 0.1 });
}

/** Arrow keys move a box; with Shift they change its size. Null for any other key. */
export function withKey(box: Box, key: string, resize: boolean): Box | null {
  const moves: Record<string, [number, number]> = {
    ArrowLeft: [-STEP, 0],
    ArrowRight: [STEP, 0],
    ArrowUp: [0, -STEP],
    ArrowDown: [0, STEP],
  };
  const by = moves[key];
  if (!by) return null;
  return within(
    resize
      ? { ...box, width: box.width + by[0], height: box.height + by[1] }
      : { ...box, x: box.x + by[0], y: box.y + by[1] },
  );
}

/** The pixels a box covers in a picture of this size, rounded outwards. */
export function pixelsOf(
  box: Box,
  width: number,
  height: number,
): { x: number; y: number; width: number; height: number } {
  const x = Math.floor(box.x * width);
  const y = Math.floor(box.y * height);
  return {
    x,
    y,
    width: Math.min(width, Math.ceil((box.x + box.width) * width)) - x,
    height: Math.min(height, Math.ceil((box.y + box.height) * height)) - y,
  };
}
