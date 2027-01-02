import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { cn } from "@/lib/utils"
import { BESIDE_LEVELS } from "@/components/floorplan/level-mode"
import type { FloorPlanLiveState, Rack } from "@/lib/api"
import { CapacityBar } from "@/components/cells/capacity-bar"
import { ColorBadge } from "@/components/cells/color-badge"
import { PortsFigure } from "@/components/cells/ports-figure"
import { CoolingFigure, PowerFigure } from "@/components/cells/power-figure"
import { RowCheckBadge } from "@/components/foldable-group"
import { PanelRow } from "@/components/map-panel"
import { OpenLink } from "@/components/open-link"
import { StatusBadge } from "@/components/status-badge"
import { LEGEND_PILL } from "@/components/map-legend"
import { WITH_PORTS } from "@/lib/port-utilization"
import {
  capacityRatio,
  hasCoolingData,
  hasPowerData,
} from "@/lib/rack-capacity"

import { HudActions } from "./hud-actions"
import type { HudActionsProps } from "./hud-actions"
import type { SceneTile } from "./world"

/**
 * The card for the rack selected in the 3D room: its name and height, how
 * full it is - space, power, cooling, ports and panel ports, as the rack page
 * and the floor plan read them - its role and status as their pills, live
 * monitoring, and the focus / flip / isolate controls with the jump-off.
 *
 * The figures come from the plan's racks when the plan has them (it is
 * coloured by them, or the popover shows ports); otherwise the card asks
 * for this one rack, the request the rack page makes.
 */
export function RackHud({
  tile,
  liveState,
  info,
  actions,
  cables,
  className,
}: {
  tile: SceneTile
  liveState: FloorPlanLiveState | null
  /** The rack from the plan's racks, when loaded. */
  info?: Rack | null
  /** Left out, the card has no such buttons. */
  actions?: HudActionsProps
  /** How many cables it has to the rack whose page this is. */
  cables?: { to: string; count: number }
  /** Moves the card, e.g. `CARD_PLACE.bottom`. */
  className?: string
}) {
  const rack = tile.rack!
  const live = liveState?.tiles[tile.id]
  const rackLive = live?.kind === "rack" ? live : null
  const own = useQuery({
    queryKey: ["rack", rack.id, WITH_PORTS],
    queryFn: () => api<Rack>(`/api/racks/${rack.id}/?include=ports`),
    enabled: !info,
  })
  const detail = info ?? own.data ?? null
  const used = rackLive?.used_units ?? detail?.used_units ?? null
  const height = rackLive?.u_height ?? rack.u_height
  const power = rackLive?.power ?? detail?.power ?? null
  const cooling = rackLive?.cooling ?? detail?.cooling ?? null
  const devices = rackLive?.device_count ?? rack.devices.length
  const panel = detail?.panel_ports
  return (
    <div
      className={cn(
        BESIDE_LEVELS,
        "absolute top-3 w-max max-w-[calc(100%-1.5rem)] min-w-64 rounded-lg border border-border bg-popover/95 p-3 text-popover-foreground shadow-lg backdrop-blur",
        className
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="font-mono text-[13px] font-semibold">
          {tile.label || rack.name}
        </span>
        <span className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <RowCheckBadge check={live?.check} />
          <span className="num">{rack.u_height}U</span>
        </span>
      </div>
      <div className="mt-1.5 grid">
        {cables && (
          <PanelRow label={`Cables to ${cables.to}`}>
            <span className="num">{cables.count}</span>
          </PanelRow>
        )}
        <PanelRow label="Devices">
          <span className="num">{devices}</span>
        </PanelRow>
        {used != null && (
          <PanelRow label="Space">
            <span className="inline-flex items-center gap-2">
              <CapacityBar
                ratio={capacityRatio(used, height)}
                className="w-10"
              />
              <span className="num text-[11px] text-muted-foreground">
                {used}/{height}U
              </span>
            </span>
          </PanelRow>
        )}
        {hasPowerData(power) && (
          <PanelRow label="Power">
            <PowerFigure power={power} bar barClassName="w-10" />
          </PanelRow>
        )}
        {hasCoolingData(cooling) && (
          <PanelRow label="Cooling">
            <CoolingFigure cooling={cooling} bar barClassName="w-10" />
          </PanelRow>
        )}
        {detail?.ports && detail.ports.total > 0 && (
          <PanelRow label="Ports">
            <PortsFigure row={detail.ports} bar barClassName="w-10" />
          </PanelRow>
        )}
        {panel && panel.total > 0 && (
          <PanelRow label="Panel ports">
            <PortsFigure row={panel} bar barClassName="w-10" />
          </PanelRow>
        )}
        {detail?.role && (
          <PanelRow label="Role">
            <ColorBadge
              name={detail.role.name}
              color={detail.role.color || undefined}
              className={LEGEND_PILL}
            />
          </PanelRow>
        )}
        {detail?.status && (
          <PanelRow label="Status">
            <StatusBadge status={detail.status} className={LEGEND_PILL} />
          </PanelRow>
        )}
      </div>
      <p className="mt-1 text-[11px] text-muted-foreground">
        double-click to zoom in
      </p>
      {actions && (
        <div className="mt-2">
          <HudActions {...actions} />
        </div>
      )}
      <OpenLink
        to="/racks/$id"
        params={{ id: rack.id }}
        search={cables ? { viz: "3d" } : {}}
        className="mt-1.5 w-full"
      >
        Open rack
      </OpenLink>
    </div>
  )
}
