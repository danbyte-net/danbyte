import { CELL } from "./canvas-geometry"

/** The cable managers that stand past a rack on the plan: a quiet strip at
 * its side (real-size.ts reachStrips). Part of the rack, so it takes no
 * clicks of its own. */
export function ReachStrips({
  strips,
  color = "var(--muted-foreground)",
  dimmed = false,
}: {
  strips: readonly { x: number; y: number; width: number; height: number }[]
  color?: string
  dimmed?: boolean
}) {
  if (!strips.length) return null
  return (
    <g
      data-part="rack-reach"
      pointerEvents="none"
      opacity={dimmed ? 0.3 : undefined}
    >
      {strips.map((s) => (
        <rect
          key={`${s.x}:${s.y}`}
          x={s.x * CELL}
          y={s.y * CELL}
          width={s.width * CELL}
          height={s.height * CELL}
          fill={color}
          fillOpacity={0.12}
          stroke={color}
          strokeOpacity={0.45}
          strokeWidth={1}
          vectorEffect="non-scaling-stroke"
        />
      ))}
    </g>
  )
}
