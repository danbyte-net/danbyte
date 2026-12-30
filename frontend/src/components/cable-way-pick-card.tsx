import { useEffect, useSyncExternalStore } from "react"
import type { ReactNode } from "react"
import { Link } from "@tanstack/react-router"
import { X } from "lucide-react"

import { useCableWayStore } from "@/lib/cable-way-store"
import type { CableWayStore } from "@/lib/cable-way-store"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import type { LoopStore } from "@/components/floorplan3d/cable-loops"
import type { SceneWay } from "@/components/floorplan3d/way-geometry"

export interface PickedLink {
  cable_id: string
  label: string
  ends: { end: string; port: string; rackName?: string }[]
}

const noSubscribe = () => () => {}
const noVersion = () => 0

/**
 * The cable picked in a rack's 3D view (docs/dcim/racks.md → Cable ways →
 * In 3D): its label, its ports in this rack, whether its way is recorded
 * or only proposed, its in-rack length and a link to the cable. Esc or ×
 * lets it go. A cord drawn as a hanging loop has no route: no state, no
 * length. Outside the canvas; the view's trace (trace-highlight) draws
 * the cable.
 */
export function PickedWayCard({
  store,
  ways,
  loops,
  links,
  className,
  trace,
}: {
  store: CableWayStore
  ways: readonly SceneWay[]
  /** The cords the view draws as loops. */
  loops?: LoopStore | null
  /** The cables to the connected racks, each end with its rack's name. */
  links?: ReadonlyMap<string, PickedLink>
  className?: string
  /** The view's trace controls (Fit, the hops), under the ends. */
  trace?: ReactNode
}) {
  const picked = useCableWayStore(store)
  useSyncExternalStore(
    loops?.subscribe ?? noSubscribe,
    loops?.getVersion ?? noVersion,
    noVersion
  )
  const loop = picked ? loops?.all.get(picked)?.cord : undefined
  const way =
    picked && !loop ? ways.find((w) => w.cable_id === picked) : undefined
  const link = picked && !loop ? links?.get(picked) : undefined
  const cable: PickedLink | undefined = loop ?? link ?? way
  useEffect(() => {
    if (!picked) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") store.select(null)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [store, picked])
  if (!cable) return null
  return (
    <div
      className={cn(
        "pointer-events-auto absolute z-10 min-w-56 rounded-md border border-border bg-popover/95 px-3 py-2 text-xs text-popover-foreground shadow-md",
        className ?? "bottom-2 left-2"
      )}
    >
      <div className="flex items-center gap-2">
        <span className="font-semibold whitespace-nowrap">
          {cable.label || "Cable"}
        </span>
        {way && (
          <Badge variant={way.state === "recorded" ? "secondary" : "outline"}>
            {way.state === "recorded" ? "Recorded" : "Proposed"}
          </Badge>
        )}
        <button
          type="button"
          aria-label="Close"
          className="ml-auto rounded-md p-0.5 text-muted-foreground hover:text-foreground"
          onClick={() => store.select(null)}
        >
          <X className="size-3.5" />
        </button>
      </div>
      <div className="mt-1 font-mono whitespace-nowrap">
        {cable.ends.map((e, i) => (
          <div key={i}>
            {[e.end, e.port, e.rackName].filter(Boolean).join(" · ")}
          </div>
        ))}
      </div>
      {way?.length_mm != null && (
        <div className="num mt-1 text-muted-foreground">
          {(way.length_mm / 1000).toFixed(2)} m in this rack
        </div>
      )}
      {trace}
      <Link
        to="/cables/$id"
        params={{ id: cable.cable_id }}
        className="mt-1 inline-block text-primary hover:underline"
      >
        Open cable
      </Link>
    </div>
  )
}
