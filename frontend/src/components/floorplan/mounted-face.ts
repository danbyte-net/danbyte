import { CELL } from "./canvas-geometry"

/**
 * How a hanging device's tile draws, on the canvas (mounted-tile.tsx) and in
 * the export (plan-svg.ts): a smaller block in the middle of its cell, set
 * off from what is under it by a rim in the page's colour - as a tray is by
 * its casing - its icon in it and its name under it. What it hangs over
 * shows, and can be clicked, round it. A tile at a device's real size (a
 * free plan) keeps its size. Tile px, (0,0) the tile's top-left corner.
 */
export const MOUNT_SHARE = 0.6
/** The rim in the page's colour. */
export const MOUNT_RIM = 2

export interface MountedFace {
  box: { x: number; y: number; w: number; h: number; r: number }
  glyph: { x: number; y: number; size: number }
  /** The bar along the front. */
  front: { x: number; y: number; width: number; height: number }
  name: { x: number; y: number; size: number }
}

export function mountedFace(
  w: number,
  h: number,
  orientation: number
): MountedFace {
  const shrink = Math.min(w, h) >= CELL * 0.9
  const side = Math.min(w, h) * MOUNT_SHARE
  const bw = shrink ? side : w
  const bh = shrink ? side : h
  const x = (w - bw) / 2
  // A little up, for the name under it.
  const y = shrink ? (h - bh) / 2 - 4 : 0
  const least = Math.min(bw, bh)
  const glyph = least * 0.62
  const t = Math.max(1, least * 0.09)
  const inset = least * 0.2
  const q = ((Math.round(orientation / 90) * 90) % 360 + 360) % 360 // prettier-ignore
  const edge = t * 0.6
  const front =
    q === 0
      ? { x: x + inset, y: y + edge, width: bw - 2 * inset, height: t }
      : q === 180
        ? {
            x: x + inset,
            y: y + bh - edge - t,
            width: bw - 2 * inset,
            height: t,
          }
        : q === 90
          ? {
              x: x + bw - edge - t,
              y: y + inset,
              width: t,
              height: bh - 2 * inset,
            }
          : { x: x + edge, y: y + inset, width: t, height: bh - 2 * inset }
  return {
    box: { x, y, w: bw, h: bh, r: Math.min(5, least * 0.2) },
    glyph: {
      x: x + (bw - glyph) / 2,
      y: y + (bh - glyph) / 2,
      size: glyph,
    },
    front,
    name: { x: w / 2, y: y + bh + 8.5, size: 7.5 },
  }
}
