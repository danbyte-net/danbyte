import { SquarePen } from "lucide-react"

import { Button } from "@/components/ui/button"

import { areaName } from "./shapes"
import type { PlanShape } from "./shapes"
import type { StructShape } from "./structure"

/** A wall, tray or area picked in the 3D room while editing. */
export interface PickedStructure {
  kind: "wall" | "tray" | "area"
  id: string
}

const KIND = { wall: "Wall", tray: "Cable tray", area: "Area" }

/** What is drawn on the 2D plan only, picked in the 3D room: its name and
 * the way to it. */
export function Edit2dPanel({
  row,
  structure,
  shapes,
  onEdit,
}: {
  row: PickedStructure
  structure: readonly StructShape[]
  shapes: readonly PlanShape[]
  onEdit: () => void
}) {
  const run = structure.find((s) => s.id === row.id)
  const area = shapes.find((s) => s.id === row.id)
  const name =
    run?.part === "tray"
      ? run.name
      : run
        ? run.label
        : area?.kind === "area"
          ? areaName(area)
          : ""
  return (
    <aside className="flex w-72 shrink-0 flex-col gap-3 border-l border-border p-4">
      <div className="grid gap-0.5">
        <span className="text-[11px] text-muted-foreground">
          {KIND[row.kind]}
        </span>
        <span className="text-sm font-medium break-words">
          {name || KIND[row.kind]}
        </span>
      </div>
      <Button variant="outline" size="sm" onClick={onEdit}>
        <SquarePen /> Edit in 2D
      </Button>
    </aside>
  )
}
