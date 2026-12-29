import { useMemo } from "react"

import { unitsText } from "@/lib/rack-pathways"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { BarButton, BarTip } from "@/components/map-toolbar"

import { fullText, managerLoads, rackManagers } from "./rack-managers"
import type { SceneRack } from "./world"

/** The most cables the card lists before it scrolls. */
const LIST_MAX_H = "max-h-48"

/**
 * The card of a horizontal cable manager picked in a rack: where it is, how
 * full, and the cables through it, each to pick.
 */
export function ManagerHud({
  rack,
  id,
  focused,
  onToggleFocus,
  onPickCable,
  className,
}: {
  rack: SceneRack
  /** Its id in the view (rack-managers). */
  id: string
  focused?: boolean
  /** The room's Focus; left out, the card has no Focus button. */
  onToggleFocus?: () => void
  onPickCable: (cableId: string) => void
  className?: string
}) {
  const found = useMemo(() => {
    const m = rackManagers(rack).find((x) => x.id === id)
    return m ? { m, load: managerLoads(rack, [m]).get(id)! } : null
  }, [rack, id])
  if (!found) return null
  const { m, load } = found
  const row = (label: string, value: React.ReactNode) => (
    <div className="flex items-baseline justify-between gap-3">
      <span className="shrink-0 text-muted-foreground">{label}</span>
      <span className="min-w-0 flex-1 text-right break-words">{value}</span>
    </div>
  )
  return (
    <div
      className={cn(
        "absolute top-3 left-3 w-64 rounded-lg border border-border bg-popover/95 p-3 text-popover-foreground shadow-lg backdrop-blur",
        className
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="min-w-0 flex-1 text-[13px] font-semibold break-words">
          {m.pathway.label}
        </span>
        <Badge
          variant={
            load.share >= 1
              ? "destructive"
              : load.share >= 0.7
                ? "warning"
                : "secondary"
          }
          className="num shrink-0"
        >
          {fullText(load.share)}
        </Badge>
      </div>
      <div className="mt-1.5 grid gap-1 text-[12px]">
        {m.part && row("Type", m.part.name)}
        {row(
          "Position",
          `${rack.name} · ${unitsText(m.pathway)}${m.rear ? " · rear" : ""}`
        )}
        {row("Cables", <span className="num">{load.ways.length}</span>)}
      </div>
      {load.ways.length > 0 && (
        <ul
          className={cn(
            "mt-1.5 -mr-1 overflow-y-auto border-t border-border pt-1.5 pr-1 text-[12px]",
            LIST_MAX_H
          )}
        >
          {load.ways.map((w) => (
            <li key={w.cable_id}>
              <button
                type="button"
                className="flex w-full items-baseline gap-2 rounded-sm px-1 py-0.5 text-left hover:bg-muted"
                onClick={() => onPickCable(w.cable_id)}
              >
                <span className="shrink-0 font-medium">
                  {w.label || "Cable"}
                </span>
                <span className="min-w-0 truncate font-mono text-[11px] text-muted-foreground">
                  {w.ends.map((e) => e.port).join(" · ")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {onToggleFocus && (
        <BarTip tip="Focus" shortcut="F">
          <BarButton
            variant={focused ? "default" : "outline"}
            className="mt-2 w-full"
            onClick={onToggleFocus}
          >
            Focus
          </BarButton>
        </BarTip>
      )}
    </div>
  )
}
