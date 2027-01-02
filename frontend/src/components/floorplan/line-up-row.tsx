import { cn } from "@/lib/utils"
import { BESIDE_LEVELS } from "./level-mode"
import { useMemo, useState } from "react"
import { Rows3 } from "lucide-react"

import type { FloorPlan, FloorPlanTile } from "@/lib/api"
import { HiddenChip } from "@/components/hidden-chip"
import { Field } from "@/components/forms"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import { CELL, tileName } from "./canvas-geometry"
import { GAP_MAX_MM } from "./rack-rows"
import type { InTheWay, RowKeep, RowWall } from "./rack-rows"
import { itemStrips, planRow, rackNoun, rowTiles } from "./real-size"
import type { RackOverlap, RowPlan } from "./real-size"
import { ReachStrips } from "./rack-reach"
import { tileResidual } from "./shapes"

/** "2 racks overlap", in the corner. Editing, it opens Line up row for the
 * first row that holds two of them; else it only says it. */
export function OverlapChip({
  overlaps,
  tiles,
  onLineUp,
  className,
}: {
  overlaps: readonly RackOverlap[]
  tiles: readonly FloorPlanTile[]
  /** Absent in View and in 3D. */
  onLineUp?: () => void
  className?: string
}) {
  const ids = new Set(overlaps.flatMap((o) => [o.a, o.b]))
  if (!ids.size) return null
  return (
    <HiddenChip
      count={ids.size}
      noun={`${rackNoun(tiles.filter((t) => ids.has(t.id)))} overlap`}
      icon={<Rows3 className="size-3.5 text-muted-foreground" />}
      action="Line up row…"
      onShowAll={onLineUp}
      className={className}
    />
  )
}

/** The first row with an overlap that lining it up would end. */
export function overlappingRow(
  overlaps: readonly RackOverlap[],
  tiles: readonly FloorPlanTile[],
  plan: Pick<FloorPlan, "layout_mode" | "cell_mm">
): string[] {
  const seen = new Set<string>()
  for (const o of overlaps) {
    if (seen.has(o.a)) continue
    const row = rowTiles([o.a], tiles, plan)
    if (row.includes(o.b)) return row
    row.forEach((id) => seen.add(id))
  }
  return []
}

export interface LineUp {
  plan: RowPlan
  count: number
  gap: string
  setGap: (v: string) => void
  keep: RowKeep
  setKeep: (v: RowKeep) => void
  apply: () => void
  close: () => void
}

/** Line up row: what it would do with the row it was opened for. Nothing
 * moves until `apply`. */
export function useLineUp({
  tiles,
  walls,
  plan,
  enabled,
  onApply,
}: {
  tiles: FloorPlanTile[]
  walls: readonly RowWall[]
  plan: FloorPlan | undefined
  enabled: boolean
  onApply: (patches: Map<string, Partial<FloorPlanTile>>) => void
}): { lineUp: LineUp | null; open: (ids: string[]) => void } {
  const [ids, setIds] = useState<string[]>([])
  const [gap, setGap] = useState("0")
  const [keep, setKeep] = useState<RowKeep>("start")
  const row = useMemo(
    () =>
      enabled && plan && ids.length > 1
        ? planRow(
            ids,
            tiles,
            walls,
            plan,
            keep,
            Math.max(0, Math.min(GAP_MAX_MM, Number(gap) || 0))
          )
        : null,
    [enabled, plan, ids, tiles, walls, keep, gap]
  )
  const close = () => setIds([])
  return {
    open: setIds,
    lineUp: row && {
      plan: row,
      count: row.places.length,
      gap,
      setGap,
      keep,
      setKeep,
      close,
      apply: () => {
        onApply(
          new Map(
            row.changed.map((t) => [
              t.id,
              {
                x: t.x,
                y: t.y,
                width: t.w,
                height: t.h,
                orientation: t.deg,
              },
            ])
          )
        )
        close()
      },
    },
  }
}

/** What stands in the way, by name. */
function wayName(
  w: InTheWay,
  tiles: readonly FloorPlanTile[],
  walls: readonly (RowWall & { label?: string })[]
): string {
  if (w.kind === "edge") return "Edge of the plan"
  if (w.kind === "tile") {
    const t = tiles.find((x) => x.id === w.id)
    return (
      (t && (tileName(t) || t.tile_type?.name || t.role_type?.name)) || "A tile"
    )
  }
  const label = walls.find((x) => x.id === w.id)?.label
  if (w.kind === "wall") return label ? `Wall ${label}` : "A wall"
  return label ? `Door in ${label}` : "A door"
}

/** The most names it lists before "2 more". */
const WAY_MAX = 4

/** Over the plan: the gap, the end that stays, what is in the way. */
export function LineUpCard({
  lineUp,
  tiles,
  walls,
}: {
  lineUp: LineUp
  tiles: readonly FloorPlanTile[]
  walls: readonly (RowWall & { label?: string })[]
}) {
  const { plan, count, gap, setGap, keep, setKeep, apply, close } = lineUp
  const gapOff =
    gap.trim() === "" || !(Number(gap) >= 0 && Number(gap) <= GAP_MAX_MM)
  const ids = new Set(plan.places.map((t) => t.id))
  return (
    <form
      role="dialog"
      aria-label="Line up row"
      data-part="line-up"
      className={cn(
        BESIDE_LEVELS,
        "pointer-events-auto absolute top-3 z-20 grid w-72 gap-3 rounded-lg border border-border bg-popover p-3 text-sm shadow-md"
      )}
      onSubmit={(e) => {
        e.preventDefault()
        if (!plan.blocked && !gapOff && plan.changed.length) apply()
      }}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return
        e.stopPropagation()
        close()
      }}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-medium">Line up row</span>
        <span className="text-xs whitespace-nowrap text-muted-foreground">
          <span className="num">{count}</span>{" "}
          {rackNoun(tiles.filter((t) => ids.has(t.id)))}
        </span>
      </div>
      {plan.blocked === "turned" ? (
        <p className="text-muted-foreground">They face different ways.</p>
      ) : (
        <>
          <Field label="Stays in place">
            <SegmentedTabs
              value={keep}
              onValueChange={setKeep}
              label="Stays in place"
              items={[
                { value: "start", label: plan.upright ? "Top" : "Left" },
                { value: "middle", label: "Middle" },
                { value: "end", label: plan.upright ? "Bottom" : "Right" },
              ]}
            />
          </Field>
          <Field
            label="Gap (mm)"
            error={gapOff ? `0 to ${GAP_MAX_MM}` : undefined}
          >
            <Input
              type="number"
              min={0}
              max={GAP_MAX_MM}
              value={gap}
              onChange={(e) => setGap(e.target.value)}
              className="h-8 text-sm"
              aria-label="Gap (mm)"
            />
          </Field>
          {plan.way.length > 0 && (
            <div className="grid justify-items-start gap-1.5">
              <Badge variant={plan.blocked ? "destructive" : "warning"}>
                In the way
              </Badge>
              <ul className="grid w-full gap-0.5">
                {plan.way.slice(0, WAY_MAX).map((w) => (
                  <li key={`${w.kind}:${w.id}`} className="truncate">
                    {wayName(w, tiles, walls)}
                  </li>
                ))}
                {plan.way.length > WAY_MAX && (
                  <li className="text-muted-foreground">
                    <span className="num">{plan.way.length - WAY_MAX}</span>{" "}
                    more
                  </li>
                )}
              </ul>
            </div>
          )}
        </>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={close}>
          Cancel
        </Button>
        <Button
          type="submit"
          size="sm"
          disabled={!!plan.blocked || gapOff || !plan.changed.length}
        >
          Line up
        </Button>
      </div>
    </form>
  )
}

/** The row's new places over the plan, before they are taken; a place that
 * meets something in the warning colour. */
export function LineUpPreview({
  plan,
  cell,
}: {
  plan: RowPlan
  /** mm per cell. */
  cell: number
}) {
  if (plan.blocked === "turned") return null
  const meets = new Set(plan.way.map((w) => w.tile))
  return (
    <g data-part="line-up-preview" pointerEvents="none">
      {plan.places.map((t) => {
        const turn = tileResidual(t.deg)
        const color = meets.has(t.id)
          ? "var(--color-amber-500)"
          : "var(--map-accent)"
        return (
          <g
            key={t.id}
            transform={
              turn
                ? `rotate(${turn} ${(t.x + t.w / 2) * CELL} ${(t.y + t.h / 2) * CELL})`
                : undefined
            }
          >
            <ReachStrips strips={itemStrips(t, cell)} color={color} />
            <rect
              x={t.x * CELL}
              y={t.y * CELL}
              width={t.w * CELL}
              height={t.h * CELL}
              fill={color}
              fillOpacity={0.16}
              stroke={color}
              strokeWidth={2}
              vectorEffect="non-scaling-stroke"
            />
          </g>
        )
      })}
    </g>
  )
}
