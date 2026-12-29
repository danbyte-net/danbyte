import type { FloorPlanTile } from "@/lib/api"
import { tileIcon } from "@/components/object-icon"

import { MOUNT_RIM, mountedFace } from "./mounted-face"
import { SOLID_MARK_OPACITY } from "./tile-face"
import { TileGlyph } from "./tile-glyph"
import type { GlyphSheet } from "./tile-glyph"
import type { TilePaint } from "./tile-paint"

/** A hanging device's tile (mounted-face.ts); its group, with the pointer
 * and the paint, is TileShape's. */
export function MountedTile({
  tile,
  w,
  h,
  paint,
  name,
  direction,
  highlighted,
  quiet,
  glyphs,
}: {
  tile: FloorPlanTile
  w: number
  h: number
  paint: TilePaint
  /** Null: drawn elsewhere, or not at all. */
  name: string | null
  direction: boolean
  highlighted: boolean
  quiet: boolean
  glyphs: GlyphSheet | null
}) {
  const { box, glyph, front, name: at } = mountedFace(w, h, tile.orientation)
  const icon = tileIcon(tile)
  const rect = { x: box.x, y: box.y, width: box.w, height: box.h, rx: box.r }
  const ring = (d: number) => ({
    x: box.x - d,
    y: box.y - d,
    width: box.w + 2 * d,
    height: box.h + 2 * d,
    rx: box.r + d,
  })
  const planned = tile.status === "planned" || tile.status === "reserved"
  return (
    <>
      <rect
        data-part="mount-rim"
        {...ring(MOUNT_RIM)}
        className="fill-background"
      />
      {paint.alarm && (
        <rect
          data-part="alarm"
          {...ring(MOUNT_RIM)}
          fill="none"
          stroke={paint.stroke}
          strokeOpacity={0.3}
          strokeWidth={3}
          pointerEvents="none"
        />
      )}
      <rect
        data-part="fill"
        {...rect}
        fill={paint.fill}
        fillOpacity={paint.fillOpacity}
        stroke={paint.stroke}
        strokeOpacity={paint.strokeOpacity}
        strokeWidth={paint.strokeWidth}
        strokeDasharray={planned ? "4 2" : undefined}
      />
      {highlighted && (
        <rect
          data-part="highlight"
          {...ring(MOUNT_RIM + 1)}
          fill="none"
          className="stroke-primary"
          strokeWidth={2}
          pointerEvents="none"
        />
      )}
      {direction && (
        <rect
          data-part="facing"
          {...front}
          rx={front.height / 2}
          fill={paint.ink ?? paint.fill}
          opacity={(paint.ink ? SOLID_MARK_OPACITY : 0.9) * (quiet ? 0.5 : 1)}
          pointerEvents="none"
        />
      )}
      {icon && (
        <TileGlyph
          part="glyph"
          name={icon}
          x={glyph.x}
          y={glyph.y}
          size={glyph.size}
          color={paint.ink ?? paint.fill}
          sheet={glyphs}
        />
      )}
      {name && (
        <text
          x={at.x}
          y={at.y}
          textAnchor="middle"
          fontSize={at.size}
          fontWeight={500}
          fill="currentColor"
          className="stroke-background"
          strokeWidth={2}
          strokeLinejoin="round"
          paintOrder="stroke"
          pointerEvents="none"
        >
          {name}
        </text>
      )}
    </>
  )
}
