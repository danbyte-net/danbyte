import { useId } from "react"

import type { BuildingMaterialRef, MaterialTexture } from "@/lib/api"
import { materialColor } from "@/lib/building-materials"

const W = 28
const H = 16

/** A few lines that tell the textures apart at this size. */
function Marks({ texture }: { texture: MaterialTexture }) {
  switch (texture) {
    case "concrete":
      return (
        <g fill="currentColor" stroke="none">
          {[
            [4, 4],
            [9, 11],
            [13, 5],
            [18, 12],
            [22, 4],
            [25, 9],
            [6, 13],
          ].map(([x, y]) => (
            <circle key={`${x}-${y}`} cx={x} cy={y} r={0.8} />
          ))}
        </g>
      )
    case "brick":
      return (
        <path d="M0 4h28M0 8h28M0 12h28M7 0v4M21 0v4M14 4v4M0 4v4M7 8v4M21 8v4M14 12v4" />
      )
    case "blocks":
      return <path d="M0 8h28M14 0v8M7 8v8M21 8v8" />
    case "drywall":
      return <path d="M14 0v16" strokeOpacity={0.35} />
    case "wood":
      return (
        <path
          d="M7 0v16M14 0v16M21 0v16M3 3v6M10 7v7M17 2v5M25 8v6"
          strokeOpacity={0.5}
        />
      )
    case "metal":
      return (
        <path d="M4 0v16M9 0v16M14 0v16M19 0v16M24 0v16" strokeOpacity={0.45} />
      )
    case "glass":
      return <path d="M8 13 17 3M14 13l6-7" strokeOpacity={0.6} />
    case "ceiling_tiles":
      return <path d="M0 8h28M9 0v16M19 0v16" />
    default:
      return null
  }
}

/** A building material as a small sample: its color and its texture. */
export function MaterialSwatch({
  material,
}: {
  material: Pick<BuildingMaterialRef, "color" | "texture">
}) {
  const clip = useId()
  return (
    <svg
      aria-hidden
      width={W}
      height={H}
      viewBox={`0 0 ${W} ${H}`}
      className="shrink-0 text-black"
      data-texture={material.texture}
    >
      <clipPath id={clip}>
        <rect width={W} height={H} rx={3} />
      </clipPath>
      <g clipPath={`url(#${clip})`}>
        <rect
          width={W}
          height={H}
          fill={materialColor("", material) ?? undefined}
          fillOpacity={material.texture === "glass" ? 0.6 : 1}
        />
        <g
          fill="none"
          stroke="currentColor"
          strokeOpacity={0.4}
          fillOpacity={0.35}
          strokeWidth={1}
        >
          <Marks texture={material.texture} />
        </g>
      </g>
      <rect
        x={0.5}
        y={0.5}
        width={W - 1}
        height={H - 1}
        rx={2.5}
        fill="none"
        className="stroke-foreground/25"
      />
    </svg>
  )
}
