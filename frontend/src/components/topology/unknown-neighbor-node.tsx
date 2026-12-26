import { memo } from "react"
import { Handle, Position } from "@xyflow/react"
import type { NodeProps } from "@xyflow/react"

import type { TopoUnknownNeighborData } from "@/lib/api"
import { cn } from "@/lib/utils"
import { GroupName } from "./group-node"
import { groupBox, groupNote } from "./group-size"
import { handleId } from "./port-handles"

// What a switch reports over LLDP or CDP and nobody documented (#581): a
// dashed, muted card the size of a site card, joined to its switches by the
// dashed line LLDP links have. A switch with many of them - phones, access
// points - gets one card that counts them.

export const UNKNOWN_NEIGHBOR = "unknown_neighbor"

const SIDES = [
  { side: "L", pos: Position.Left },
  { side: "R", pos: Position.Right },
  { side: "T", pos: Position.Top },
  { side: "B", pos: Position.Bottom },
] as const

const HANDLE = "!h-1 !w-1 !border-0 !bg-transparent"

/** Whether a payload node's data is an undocumented neighbour's. */
export function isUnknownNeighbor(
  data: unknown
): data is TopoUnknownNeighborData {
  return !!data && (data as { kind?: string }).kind === UNKNOWN_NEIGHBOR
}

export const UnknownNeighborNode = memo(function UnknownNeighborNode({
  data,
  selected,
}: NodeProps) {
  const d = data as unknown as TopoUnknownNeighborData
  const box = groupBox(d)
  return (
    <div
      className={cn(
        "flex flex-col justify-center gap-1 overflow-hidden rounded-lg border-2 border-dashed bg-background px-3 text-muted-foreground transition-opacity",
        selected
          ? "border-primary ring-2 ring-primary/30"
          : "border-muted-foreground/40",
        d.dimmed && "opacity-30"
      )}
      style={{ width: box.width, height: box.height }}
      data-unknown-neighbor={d.neighbors[0]?.id}
    >
      {SIDES.map(({ side, pos }) => (
        <span key={side} className="contents">
          <Handle
            type="target"
            id={handleId("n", side)}
            position={pos}
            isConnectable={false}
            className={HANDLE}
          />
          <Handle
            type="source"
            id={handleId("n", side)}
            position={pos}
            isConnectable={false}
            className={HANDLE}
          />
        </span>
      ))}
      <div className="flex items-baseline gap-2">
        <GroupName rows={box.rows} />
        <span className="shrink-0 text-[11px] whitespace-nowrap">Unknown</span>
      </div>
      <div className="truncate text-[11px]">{groupNote(d)}</div>
    </div>
  )
})
