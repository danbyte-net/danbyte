import { Fragment } from "react"
import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { Box, ChevronDown, LayoutGrid, MapPin } from "lucide-react"

import { apiAll } from "@/lib/api-all"
import type { FloorPlanRegionArea, FloorPlanTile } from "@/lib/api"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

/** The tiles that link to one object (`/api/floor-plan-tiles/?<kind>=<id>`). */
function usePlacements(kind: "device" | "rack" | "cabinet", id?: string) {
  return useQuery({
    queryKey: ["floor-tile-placement", kind, id],
    queryFn: () =>
      apiAll<FloorPlanTile>(`/api/floor-plan-tiles/?${kind}=${id}`),
    enabled: !!id,
  })
}

/** "HQ · Ground", or the floor's name when its floor plan is named alike. */
export function floorLabel(a: FloorPlanRegionArea): string {
  const fp = a.floor_plan
  return fp.stack && fp.stack.name !== fp.name
    ? `${fp.stack.name} · ${fp.name}`
    : fp.name
}

/**
 * "Show on floor plan" - opens the plan where this rack, cabinet or device is
 * placed, zoomed onto its tile - or, for a room, the plan its area is drawn
 * on, zoomed onto that area (`roomAreas`: the room's `plan/` read). For a device, falls back to its rack's or
 * cabinet's placement ("via rack", "via cabinet") when the device itself
 * isn't tiled. Placed on several plans (a device tile and its rack, or a
 * second what-if plan) - a menu lists them. Renders nothing when nothing is
 * placed.
 *
 * `siteMap` folds the device's Site map jump into the same control (#507):
 * one place to look an object up on a map, a "Show on" menu when there is
 * more than one.
 */
export function ShowOnFloorPlan({
  deviceId,
  rackId,
  cabinetId,
  roomAreas,
  siteMap,
}: {
  deviceId?: string
  rackId?: string
  cabinetId?: string
  roomAreas?: readonly FloorPlanRegionArea[]
  /** The device to centre the geographic Site map on, when it has
   * coordinates. */
  siteMap?: { deviceId: string; hasCoords: boolean }
}) {
  const deviceQ = usePlacements("device", deviceId)
  const rackQ = usePlacements("rack", rackId)
  const cabinetQ = usePlacements("cabinet", cabinetId)
  // A rack's or a cabinet's tile is where a DEVICE sits only by way of it;
  // on the rack's or the cabinet's own page it is simply where it stands.
  const via = (what: "rack" | "cabinet") => (deviceId ? what : null)
  const tiles = [
    ...(deviceQ.data?.results ?? []).map((t) => ({ tile: t, via: null })),
    ...(rackQ.data?.results ?? []).map((t) => ({ tile: t, via: via("rack") })),
    ...(cabinetQ.data?.results ?? []).map((t) => ({
      tile: t,
      via: via("cabinet"),
    })),
  ]
  const placements: Placement[] = [
    ...tiles.flatMap(({ tile, via: by }) =>
      tile.floor_plan
        ? [
            {
              key: tile.id,
              planId: tile.floor_plan.id,
              name: tile.floor_plan.name,
              via: by,
              // By way of a container: the device to show in it.
              search: {
                tile: tile.id,
                ...(by && deviceId ? { device: deviceId } : {}),
              },
            },
          ]
        : []
    ),
    ...(roomAreas ?? []).map((a) => ({
      key: a.id,
      planId: a.floor_plan.id,
      name: floorLabel(a),
      via: null,
      search: { area: a.id },
    })),
  ]
  const onSiteMap = siteMap?.hasCoords ? siteMap.deviceId : null
  if (placements.length === 0 && !onSiteMap) return null
  const label = (p: Placement) => `${p.name}${p.via ? ` (via ${p.via})` : ""}`
  if (placements.length === 0 && onSiteMap)
    return (
      <Button variant="outline" size="sm" asChild>
        <Link to="/site-map" search={{ focus: onSiteMap }}>
          <MapPin className="h-3.5 w-3.5" /> Site map
        </Link>
      </Button>
    )
  const first = placements[0]
  // One plan: the button goes there, and the arrow beside it has the other
  // ways to look. Several: the button lists them.
  const only = placements.length === 1 ? first : null
  const menu = (
    <DropdownMenuContent align="end" className="w-auto">
      {placements.map((p) => (
        <Fragment key={p.key}>
          {!only && (
            <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">
              {label(p)}
            </DropdownMenuLabel>
          )}
          <DropdownMenuItem asChild>
            <Link
              to="/floorplans/$id"
              params={{ id: p.planId }}
              search={p.search}
            >
              <LayoutGrid className="h-3.5 w-3.5" /> Floor plan 2D
            </Link>
          </DropdownMenuItem>
          <DropdownMenuItem asChild>
            <Link
              to="/floorplans/$id"
              params={{ id: p.planId }}
              search={{ ...p.search, viz: "3d" }}
            >
              <Box className="h-3.5 w-3.5" /> Floor plan 3D
            </Link>
          </DropdownMenuItem>
        </Fragment>
      ))}
      {onSiteMap && (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuItem asChild>
            <Link to="/site-map" search={{ focus: onSiteMap }}>
              <MapPin className="h-3.5 w-3.5" /> Site map
            </Link>
          </DropdownMenuItem>
        </>
      )}
    </DropdownMenuContent>
  )
  if (only)
    return (
      <div className="flex">
        <Button
          variant="outline"
          size="sm"
          className="rounded-r-none border-r-0"
          asChild
        >
          <Link
            to="/floorplans/$id"
            params={{ id: only.planId }}
            search={only.search}
          >
            <LayoutGrid className="h-3.5 w-3.5" />
            {only.via
              ? `On floor plan (via ${only.via})`
              : "Show on floor plan"}
          </Link>
        </Button>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="outline"
              size="sm"
              className="rounded-l-none px-1.5"
              aria-label="More ways to show it"
            >
              <ChevronDown className="h-3 w-3 opacity-60" />
            </Button>
          </DropdownMenuTrigger>
          {menu}
        </DropdownMenu>
      </div>
    )
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm">
          <LayoutGrid className="h-3.5 w-3.5" />
          {onSiteMap ? "Show on" : "Show on floor plan"}
          <ChevronDown className="h-3 w-3 opacity-60" />
        </Button>
      </DropdownMenuTrigger>
      {menu}
    </DropdownMenu>
  )
}

/** One plan to open: zoomed onto a tile or onto an area. */
interface Placement {
  key: string
  planId: string
  name: string
  via: "rack" | "cabinet" | null
  search: { tile: string; device?: string } | { area: string }
}
