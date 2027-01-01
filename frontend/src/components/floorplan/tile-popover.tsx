import { useEffect, useRef, useState } from "react"
import { cn } from "@/lib/utils"
import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { Maximize2 } from "lucide-react"

import {
  api,
  type CheckStatus,
  type CustomField,
  type Device,
  type Interface,
  type FloorPlanLiveState,
  type FloorPlanTile,
  type FloorTileRackState,
  type Rack,
  type ImagePorts,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { cabinetState } from "@/components/floorplan/cabinet-tile"
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover"
import { Badge } from "@/components/ui/badge"
import { StatusBadge } from "@/components/status-badge"
import { CheckStatusBadge } from "@/components/monitoring/status-badge"
import { Loading } from "@/components/loading"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { IconTip } from "@/components/icon-tip"
import { ColorBadge } from "@/components/cells/color-badge"
import { TagList } from "@/components/cells/tag-list"
import {
  formatCustomValue,
  useCustomFieldDefs,
} from "@/components/custom-field-display"
import { tileName } from "@/components/floorplan/floor-canvas"
import { CapacityBar } from "@/components/cells/capacity-bar"
import { PortsFigure } from "@/components/cells/ports-figure"
import { CoolingFigure, PowerFigure } from "@/components/cells/power-figure"
import { FaceplateView } from "@/components/device-faceplate"
import type { FaceplateSide } from "@/lib/faceplate-layout"
import { useDateFormat } from "@/lib/datetime"
import {
  capacityRatio,
  formatWatts,
  hasCoolingData,
  hasPowerData,
} from "@/lib/rack-capacity"
import { FOV_DEG, FOV_REACH, lensesOf } from "./camera-view"
import { tileHasFov } from "./canvas-geometry"
import { MOUNT_LABEL, isMounted } from "./mounting"
import { shownLink } from "./shown-link"

type LiveTile = FloorPlanLiveState["tiles"][string]

/** The linked object, once fetched. Rack, Cabinet and Device share enough
 * shape (role/status/description/tags/custom_fields) that the linked_* fields
 * work for all three; the ones only some of them have simply render null on
 * the others. */
export type LinkedDetail = Partial<Rack> &
  Partial<Device> &
  // A linked cooling source's load and kind (#434), from its detail.
  Partial<{
    capacity: { available_w: number; heat_allocated_w: number }
    type_display: string
  }>

/** Which link kinds carry enough detail to be worth fetching. */
/** A field's `render` is called as a plain function, so it cannot hold a
 * hook - the timestamp gets its own component to read the viewer's timezone
 * from. */
/** A plan position or size in cells: a free plan stores fractions, so at
 * most two decimals, trailing zeros dropped. */
export function formatCells(v: number): string {
  if (!Number.isFinite(v)) return "—"
  const r = Math.round(v * 100) / 100
  return String(Object.is(r, -0) ? 0 : r)
}

function Stamp({ iso }: { iso: string }) {
  const { formatDateTime } = useDateFormat()
  return <span className="num text-[11px]">{formatDateTime(iso)}</span>
}

const DETAIL_ENDPOINT: Record<string, string> = {
  rack: "/api/racks",
  cabinet: "/api/cabinets",
  device: "/api/devices",
  coolingsource: "/api/cooling-sources",
}

/** Which custom-field model a link kind maps to, for formatting cf_* values. */
const CF_MODEL: Record<string, string> = {
  rack: "rack",
  cabinet: "cabinet",
  device: "device",
  coolingsource: "coolingsource",
}

/** Tile status → semantic badge tone. A tile's status is a plain string union
 * (not a Status object), so it can't use StatusBadge. */
const STATUS_TONE: Record<
  string,
  "success" | "warning" | "secondary" | "destructive"
> = {
  active: "success",
  planned: "warning",
  reserved: "warning",
  decommissioning: "destructive",
}

/** Everything a field renderer is allowed to read. */
export interface PopoverCtx {
  tile: FloorPlanTile
  live?: LiveTile
  /** The linked rack/device, if fetched. Undefined while loading or when no
   * configured field needs it. */
  linked?: LinkedDetail | null
  /** Custom-field definitions for the linked object's model, for formatting. */
  cfDefs?: CustomField[]
  /** A rack tile's rack as the plan's racks list it, port figures and all
   * (`GET /api/racks/?floor_plan=…&include=ports`) - fetched once for the
   * plan while a field or the plan's colouring needs it, never per tile. */
  planRack?: Rack | null
}

export interface PopoverField {
  /** Row label. */
  label: string
  /** Return null to omit the row entirely (the field has nothing to say). */
  render: (ctx: PopoverCtx) => React.ReactNode | null
  /** Needs the linked object fetched. */
  needsLinked?: boolean
  /** Render full-width under the rows instead of as a label/value pair, and
   * widen the popover. For pictures - a faceplate has nothing to say in a
   * 5.5rem label column. */
  wide?: boolean
}

/** A device's front (or rear) panel, small enough to sit in the popover.
 *
 * Answers "what does this box look like" without leaving the floor plan (#102).
 * The interfaces are fetched only when this field is configured AND the tile
 * links a device, so a plan of plain tiles still costs nothing. */
function TileFaceplate({
  deviceId,
  deviceTypeId,
  deviceImagePorts,
  deviceName,
}: {
  deviceId: string
  deviceTypeId: string
  /** The large view's title. */
  deviceName?: string
  /** The device's own photo-port override, when it has one. */
  deviceImagePorts?: ImagePorts | null
}) {
  const [side, setSide] = useState<FaceplateSide>("front")
  const [large, setLarge] = useState(false)
  const ifaces = useQuery({
    queryKey: ["device-interfaces", deviceId],
    queryFn: () => apiAll<Interface>(`/api/devices/${deviceId}/interfaces/`),
    staleTime: 60_000,
  })
  const dt = useQuery({
    queryKey: ["device-type-images", deviceTypeId],
    queryFn: () =>
      api<{
        front_image?: string | null
        rear_image?: string | null
        image_ports?: ImagePorts | null
      }>(`/api/device-types/${deviceTypeId}/`),
    staleTime: 5 * 60_000,
  })
  if (ifaces.isLoading) return <Loading className="min-h-16" />
  // A rear side is only worth offering when there is something to show there.
  const hasRear = !!dt.data?.rear_image
  // No mapped ports on this side but an uploaded photo: show the photo as
  // it is, rather than a drawn panel that ignores the picture.
  const doc = deviceImagePorts ?? dt.data?.image_ports
  const mapped = (doc?.[side].length ?? 0) > 0
  const photo = side === "front" ? dt.data?.front_image : dt.data?.rear_image
  // The same face at two sizes: fitted to the popover, and to the screen.
  const face = (big: boolean) =>
    !mapped && photo ? (
      <img
        src={photo}
        alt={`${side} of the device`}
        className={cn(
          "mx-auto block h-auto w-auto max-w-full select-none",
          big ? "max-h-[75dvh]" : "max-h-56 cursor-zoom-in"
        )}
        draggable={false}
        onClick={big ? undefined : () => setLarge(true)}
      />
    ) : (
      <FaceplateView
        deviceId={deviceId}
        deviceTypeId={deviceTypeId}
        interfaces={ifaces.data?.results ?? []}
        side={side}
        fit="container"
        photoMaxHeight={big ? "75dvh" : "14rem"}
        menus={false}
      />
    )
  const sides = hasRear && (
    <span className="flex items-center gap-0.5 rounded-md border border-border p-0.5">
      {(["front", "rear"] as const).map((sd) => (
        <button
          key={sd}
          type="button"
          className={
            "rounded px-1.5 py-0.5 text-[10px] capitalize " +
            (side === sd
              ? "bg-muted font-medium text-foreground"
              : "text-muted-foreground hover:text-foreground")
          }
          onClick={() => setSide(sd)}
        >
          {sd}
        </button>
      ))}
    </span>
  )
  return (
    <div className="grid gap-1">
      <div className="overflow-hidden rounded-md border border-border">
        {face(false)}
      </div>
      <div className="flex items-center justify-end gap-1">
        {sides}
        <IconTip label="View larger">
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            onClick={() => setLarge(true)}
          >
            <Maximize2 />
          </Button>
        </IconTip>
      </div>
      <Dialog open={large} onOpenChange={setLarge}>
        <DialogContent size="6xl" className="gap-3">
          <DialogHeader>
            <DialogTitle>{deviceName || "Faceplate"}</DialogTitle>
          </DialogHeader>
          <div className="min-w-0">{face(true)}</div>
          {sides && <div className="flex justify-end">{sides}</div>}
        </DialogContent>
      </Dialog>
    </div>
  )
}

const rack = (live?: LiveTile): FloorTileRackState | null =>
  live?.kind === "rack" ? live : null

/**
 * The popover's field vocabulary - a **registry**, not a switch.
 *
 * Adding a field is one entry here; nothing else changes. (Our netbox-map plugin
 * assembles popover content in a big `switch`, so every new field is a code edit
 * in two places - this is the fix for that.)
 *
 * Every field below resolves from the tile + the already-polled live state, so
 * the popover never fetches. Fields that WOULD need a fetch (primary IP, MAC,
 * cable trace) are deliberately absent for now; they slot in later as entries
 * that lazily load and re-render.
 */
export const POPOVER_FIELDS: Record<string, PopoverField> = {
  name: {
    label: "Name",
    render: ({ tile }) => tileName(tile) || null,
  },
  type: {
    label: "Type",
    render: ({ tile }) => tile.tile_type?.name ?? tile.role_type?.name ?? null,
  },
  status: {
    label: "Status",
    render: ({ tile }) =>
      tile.status ? (
        <Badge variant={STATUS_TONE[tile.status] ?? "secondary"}>
          {tile.status}
        </Badge>
      ) : null,
  },
  position: {
    label: "Position",
    render: ({ tile }) => (
      <span className="num">
        {formatCells(tile.x)}, {formatCells(tile.y)}
      </span>
    ),
  },
  size: {
    label: "Size",
    render: ({ tile }) => (
      <span className="num">
        {formatCells(tile.width)}×{formatCells(tile.height)}
      </span>
    ),
  },
  orientation: {
    label: "Facing",
    render: ({ tile }) => {
      // Racks and cabinets always show which way the front points; other
      // tiles only when rotated. Same compass the 3D room + facing edge use.
      const word = { 0: "up", 90: "right", 180: "down", 270: "left" }[
        tile.orientation
      ]
      const fronted =
        tile.linked?.kind === "rack" || tile.linked?.kind === "cabinet"
      if (!fronted && !tile.orientation) return null
      return (
        <span>
          {word}
          <span className="num text-muted-foreground">
            {" "}
            · {tile.orientation}°
          </span>
        </span>
      )
    },
  },
  mounting: {
    label: "Mounting",
    render: ({ tile }) =>
      isMounted(tile) ? (
        <span>
          {MOUNT_LABEL[tile.mount!]}
          {tile.height_above_floor_mm != null && (
            <span className="num text-muted-foreground">
              {" "}
              · {tile.height_above_floor_mm} mm
            </span>
          )}
        </span>
      ) : null,
  },
  utilization: {
    label: "Utilization",
    render: ({ live }) => {
      const r = rack(live)
      const ratio = r ? capacityRatio(r.used_units, r.u_height) : null
      if (!r || ratio == null) return null
      return (
        <span className="flex items-center gap-2">
          {/* Narrower than a table cell's: "42/42U · 100%" fits beside it. */}
          <CapacityBar ratio={ratio} className="w-10" />
          <span className="num text-[11px]">
            {r.used_units}/{r.u_height}U · {Math.round(ratio * 100)}%
          </span>
        </span>
      )
    },
  },
  power: {
    label: "Power",
    render: ({ live }) => {
      // Demand / supply, as the rack page reads it.
      const r = rack(live)
      if (!r || !hasPowerData(r.power)) return null
      return <PowerFigure power={r.power} className="text-[11px]" />
    },
  },
  cooling: {
    label: "Cooling",
    render: ({ live }) => {
      // Heat / cooling capacity (#434), as the rack page reads it.
      const r = rack(live)
      if (!r || !hasCoolingData(r.cooling)) return null
      return <CoolingFigure cooling={r.cooling} className="text-[11px]" />
    },
  },
  source_load: {
    label: "Cooling",
    needsLinked: true,
    // A cooling source's load (#434): the heat of the racks its feeds reach
    // against its rating - a source tile's "utilization".
    render: ({ tile, linked }) => {
      const c = tile.linked?.kind === "coolingsource" ? linked?.capacity : null
      if (!c) return null
      const ratio = capacityRatio(c.heat_allocated_w, c.available_w)
      return (
        // Wraps onto a second line rather than clipping at the popover edge.
        <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
          <CapacityBar ratio={ratio} className="w-10" />
          <span className="num text-[11px]">
            {formatWatts(c.heat_allocated_w)}
            {c.available_w > 0 && ` / ${formatWatts(c.available_w)}`}
          </span>
          {linked?.type_display && (
            <span className="text-[11px] text-muted-foreground">
              {linked.type_display}
            </span>
          )}
        </span>
      )
    },
  },
  ports: {
    label: "Ports",
    // A rack's ports in use, then its patch-panel ports - the split the
    // racks list and the rack page show - each opening the per-device
    // breakdown on the Port utilization page.
    render: ({ tile, planRack }) => {
      if (tile.linked?.kind !== "rack" || !planRack?.ports) return null
      const rows = [
        { key: "ports", row: planRack.ports, label: null },
        { key: "panel", row: planRack.panel_ports, label: "Panel" },
      ].filter((r) => r.row && r.row.total > 0)
      if (rows.length === 0) return null
      return (
        <span className="grid gap-0.5">
          {rows.map((r) => (
            <Link
              key={r.key}
              to="/port-utilization"
              search={{ rack: planRack.id }}
              className="flex items-center gap-2 hover:underline"
            >
              <PortsFigure row={r.row} bar barClassName="w-10" />
              {r.label && (
                <span className="text-[11px] text-muted-foreground">
                  {r.label}
                </span>
              )}
            </Link>
          ))}
        </span>
      )
    },
  },
  weight: {
    label: "Weight",
    render: ({ live }) => {
      const r = rack(live)
      if (!r || !r.total_weight_kg) return null
      return (
        <span className="num text-[11px]">
          {r.total_weight_kg}
          {r.max_weight_kg ? ` / ${r.max_weight_kg}` : ""} kg
        </span>
      )
    },
  },
  device_count: {
    label: "Devices",
    render: ({ live }) => {
      const r = rack(live) ?? cabinetState(live)
      return r ? <span className="num">{r.device_count}</span> : null
    },
  },
  rail_count: {
    label: "Rails",
    render: ({ live }) => {
      const c = cabinetState(live)
      return c ? <span className="num">{c.rail_count}</span> : null
    },
  },
  check: {
    label: "Monitoring",
    render: ({ live }) => {
      const c = live?.check
      if (!c) return null
      // The real monitoring status pill (same palette as everywhere else),
      // not a bare dot - matches the "Object status" badge above it.
      return <CheckStatusBadge status={c as CheckStatus} />
    },
  },
  color: {
    label: "Color",
    render: ({ tile }) => {
      const c = tile.color
      if (!c) return null
      return (
        <span className="inline-flex items-center gap-1.5">
          <span
            className="size-2.5 rounded-[3px] border border-border"
            style={{ background: c }}
          />
          <span className="font-mono text-[11px]">{c}</span>
        </span>
      )
    },
  },
  fov: {
    label: "Coverage",
    render: ({ tile }) => {
      if (!tileHasFov(tile)) return null
      const lens = lensesOf(tile)?.lenses[0]
      if (lens)
        return (
          <span className="num text-[11px]">
            {lens.h}° × {lens.v}°
          </span>
        )
      const reach = tile.fov_distance ?? FOV_REACH
      if (tile.fov_ptz)
        return <span className="num text-[11px]">PTZ · {reach} cells</span>
      return (
        <span className="num text-[11px]">
          {tile.fov_deg ?? FOV_DEG}° · {reach} cells
          {tile.fov_direction != null ? ` @ ${tile.fov_direction}°` : ""}
        </span>
      )
    },
  },
  plan: {
    label: "Plan",
    render: ({ tile }) => tile.floor_plan?.name ?? null,
  },
  created: {
    label: "Created",
    render: ({ tile }) =>
      tile.created_at ? <Stamp iso={tile.created_at} /> : null,
  },
  updated: {
    label: "Updated",
    render: ({ tile }) =>
      tile.updated_at ? <Stamp iso={tile.updated_at} /> : null,
  },

  // ── The linked rack/device. These trigger the lazy fetch; each renders null
  //    on an object that doesn't carry the field (a rack has no primary IP), so
  //    turning one on is safe across mixed tile types. ──
  linked_status: {
    label: "Object status",
    needsLinked: true,
    render: ({ linked }) =>
      linked?.status ? <StatusBadge status={linked.status} /> : null,
  },
  linked_role: {
    label: "Object role",
    needsLinked: true,
    render: ({ linked }) =>
      linked?.role ? (
        <ColorBadge name={linked.role.name} color={linked.role.color} />
      ) : null,
  },
  linked_site: {
    label: "Site",
    needsLinked: true,
    render: ({ linked }) => linked?.site?.name ?? null,
  },
  linked_description: {
    label: "Description",
    needsLinked: true,
    render: ({ linked }) => linked?.description || null,
  },
  linked_tags: {
    label: "Tags",
    needsLinked: true,
    render: ({ linked }) =>
      linked?.tags?.length ? <TagList tags={linked.tags} /> : null,
  },
  faceplate: {
    label: "Faceplate",
    needsLinked: true,
    wide: true,
    // Devices only: a rack tile links a rack, which has an elevation rather
    // than a faceplate. Renders the type's photo when it has mapped ports,
    // else the drawn panel - the same choice the device page makes.
    render: ({ tile, linked }) =>
      tile.linked?.kind === "device" &&
      tile.linked.id &&
      linked?.device_type?.id ? (
        <TileFaceplate
          deviceId={tile.linked.id}
          deviceTypeId={linked.device_type.id}
          deviceImagePorts={linked.image_ports ?? null}
          deviceName={tile.linked.name}
        />
      ) : null,
  },
  linked_numid: {
    label: "ID",
    needsLinked: true,
    render: ({ linked }) =>
      linked?.numid != null ? (
        <span className="num">#{linked.numid}</span>
      ) : null,
  },
  linked_primary_ip: {
    label: "Primary IP",
    needsLinked: true,
    render: ({ linked }) =>
      linked?.primary_ip ? (
        <span className="font-mono text-[11px]">
          {linked.primary_ip.ip_address}
        </span>
      ) : null,
  },
  linked_serial: {
    label: "Serial",
    needsLinked: true,
    render: ({ linked }) =>
      linked?.serial_number ? (
        <span className="font-mono text-[11px]">{linked.serial_number}</span>
      ) : null,
  },
  linked_asset_tag: {
    label: "Asset tag",
    needsLinked: true,
    render: ({ linked }) =>
      linked?.asset_tag ? (
        <span className="font-mono text-[11px]">{linked.asset_tag}</span>
      ) : null,
  },
}

/** Custom fields ride a generic `cf_<key>` convention - never enumerated, since
 * the tenant defines them (zero pre-filled data). Resolved against the linked
 * object's values + its field definitions, so the value formats the same way it
 * does on the object's own detail page. */
const CF_PREFIX = "cf_"

function cfField(key: string): PopoverField {
  const cfKey = key.slice(CF_PREFIX.length)
  return {
    label: cfKey,
    needsLinked: true,
    render: ({ linked, cfDefs }) => {
      const values = linked?.custom_fields
      if (!values || !(cfKey in values)) return null
      const def = cfDefs?.find((d) => d.key === cfKey)
      const v = values[cfKey]
      if (v === null || v === undefined || v === "") return null
      return formatCustomValue(def, v)
    },
  }
}

/** Resolve a configured key to its field, including dynamic `cf_*` ones. */
export function resolvePopoverField(key: string): PopoverField | null {
  if (key.startsWith(CF_PREFIX)) return cfField(key)
  return POPOVER_FIELDS[key] ?? null
}

/** Default field order + set when nothing is configured. */
export const DEFAULT_POPOVER_FIELDS = [
  "name",
  "type",
  "status",
  "linked",
  "utilization",
  "position",
  "size",
]

/** What a cabinet's tile shows where a rack's shows `utilization`: a
 * cabinet has no units to fill, so how full it is reads as the devices and
 * rails it carries. A key the list names elsewhere keeps its own place. */
const CABINET_FILL = ["device_count", "rail_count"]

/** The configured keys as they apply to one tile. */
export function fieldsForTile(fields: string[], tile: FloorPlanTile): string[] {
  // A cooling source's utilization is its load against its rating (#434).
  if (tile.linked?.kind === "coolingsource")
    return fields.flatMap((k) =>
      k === "utilization" && !fields.includes("source_load")
        ? ["source_load"]
        : [k]
    )
  if (tile.linked?.kind !== "cabinet") return fields
  return fields.flatMap((k) =>
    k === "utilization" ? CABINET_FILL.filter((c) => !fields.includes(c)) : [k]
  )
}

export interface HoverTarget {
  tile: FloorPlanTile
  x: number
  y: number
  /** Pinned by a click - survives pointer-leave, dismissed by Esc/outside. */
  pinned: boolean
  /** Hangs under the anchor (a tile wearing handles) rather than over it. */
  below?: boolean
}

/**
 * Lazily fetch the tile's linked rack/device - only when a configured field
 * actually needs it, and only for kinds that carry detail.
 *
 * Deliberately lazy: the vast majority of popovers show tile-intrinsic fields
 * and must stay fetch-free. React Query caches per object, so hovering the same
 * rack twice costs one request, and the popover re-renders when it lands.
 */
function useLinkedDetail(tile: FloorPlanTile | undefined, needed: boolean) {
  // A Hidden link has nothing to fetch.
  const linked = shownLink(tile?.linked)
  const base = linked ? DETAIL_ENDPOINT[linked.kind] : undefined
  const enabled = !!(needed && base && linked)
  const detail = useQuery({
    queryKey: ["floorplan-linked", linked?.kind, linked?.id],
    queryFn: () => api<LinkedDetail>(`${base}/${linked!.id}/`),
    enabled,
    staleTime: 60_000,
  })
  const model = linked ? CF_MODEL[linked.kind] : undefined
  const defs = useCustomFieldDefs(model ?? "")
  return {
    linked: enabled ? (detail.data ?? null) : undefined,
    cfDefs: model ? defs.data?.results : undefined,
    loading: enabled && detail.isLoading,
  }
}

/**
 * The tile popover - replaces the SVG `<title>` the browser used to render.
 *
 * Anchored to a zero-size div at the hovered point (the canvas reports
 * screen-space coords), so Radix handles collision-flipping, Esc and
 * outside-click for us. Hover previews after a short delay; a click pins it so
 * the content can actually be read and its links clicked - the thing a native
 * tooltip (and netbox-map's hover-only popover) can never do.
 */
export function TilePopover({
  target,
  live,
  planRack,
  fields,
  onOpenChange,
  renderLinked,
  renderActions,
}: {
  target: HoverTarget | null
  live?: LiveTile
  /** The hovered rack tile's rack from the plan's racks, when loaded. */
  planRack?: Rack | null
  /** Ordered field keys to show. Unknown keys are ignored. */
  fields: string[]
  onOpenChange: (open: boolean) => void
  /** The linked-object link, injected so this component stays route-agnostic. */
  renderLinked?: (tile: FloorPlanTile) => React.ReactNode
  /** Actions (e.g. "Contents & trace") - rendered only when PINNED, since an
   * unpinned preview is pointer-transparent and can't be clicked. */
  renderActions?: (tile: FloorPlanTile) => React.ReactNode
}) {
  const open = !!target
  const shown = target ? fieldsForTile(fields, target.tile) : fields

  // Resolve once so we know whether anything needs the linked object BEFORE
  // fetching it - a popover of tile-intrinsic fields must stay fetch-free.
  const resolved = shown
    .filter((k) => k !== "linked")
    .map((key) => ({ key, field: resolvePopoverField(key) }))
    .filter((r): r is { key: string; field: PopoverField } => !!r.field)
  const needsLinked = resolved.some((r) => r.field.needsLinked)
  const { linked, cfDefs, loading } = useLinkedDetail(target?.tile, needsLinked)

  const ctx: PopoverCtx | null = target
    ? { tile: target.tile, live, linked, cfDefs, planRack }
    : null

  // Build the rows in configured order, dropping any field with nothing to say
  // and any key the registry doesn't know (stale config must never crash).
  const rows: {
    key: string
    label: string
    node: React.ReactNode
    wide?: boolean
  }[] = []
  if (ctx) {
    for (const key of shown) {
      if (key === "linked") {
        const node = renderLinked?.(ctx.tile)
        if (node) rows.push({ key, label: "Linked", node })
        continue
      }
      const field = resolvePopoverField(key)
      if (!field) continue
      const node = field.render(ctx)
      if (node === null || node === undefined || node === "") continue
      rows.push({ key, label: field.label, node, wide: field.wide })
    }
  }
  // A picture needs room the 5.5rem label column can't give it.
  const wideRows = rows.filter((r) => r.wide)
  const pairRows = rows.filter((r) => !r.wide)

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverAnchor asChild>
        <div
          className="pointer-events-none absolute"
          style={{ left: target?.x ?? 0, top: target?.y ?? 0 }}
        />
      </PopoverAnchor>
      <PopoverContent
        data-selection-card=""
        side={target?.below ? "bottom" : "top"}
        align="start"
        sideOffset={12}
        // Pinned near the canvas edge it stays wholly on screen.
        collisionPadding={8}
        sticky="always"
        // A faceplate at w-80 was an unreadable postage stamp - the wide
        // variant gets real room, capped to the viewport. Never taller than
        // the room it has: the rows scroll, the name and actions stay.
        className={cn(
          "max-h-(--radix-popover-content-available-height) gap-0 p-3",
          wideRows.length ? "w-[min(38rem,calc(100vw-2rem))]" : "w-64"
        )}
        // Unpinned it's a preview: never steal focus, and let the pointer through
        // so moving to the next tile doesn't fight the popover.
        onOpenAutoFocus={(e) => {
          if (!target?.pinned) e.preventDefault()
        }}
        // A click on the CANVAS is ours to interpret (pin this tile, re-pin
        // another, or close on the background). Without this, Radix's dismiss
        // races the same click and cancels the pin - so the first click looked
        // like it did nothing and only a double-click appeared to work. Clicks
        // truly outside (header, sidebar) still dismiss normally.
        onPointerDownOutside={(e) => {
          const t = e.detail.originalEvent.target as Element | null
          if (t?.closest?.("[data-floor-canvas]")) e.preventDefault()
        }}
        style={target?.pinned ? undefined : { pointerEvents: "none" }}
      >
        {ctx && (
          <>
            <p className="shrink-0 truncate text-sm font-medium">
              {tileName(ctx.tile) ||
                ctx.tile.tile_type?.name ||
                ctx.tile.role_type?.name ||
                "Tile"}
            </p>
            <div
              data-part="popover-body"
              className="-mx-1.5 mt-2 min-h-0 flex-1 overflow-y-auto overscroll-contain px-1.5"
            >
              {/* Striped two-column rows, like the site map's inspector. */}
              <dl className="-mx-1.5 grid overflow-hidden rounded-md text-[13px]">
                {pairRows.map((r, i) => (
                  <div
                    key={r.key}
                    className={cn(
                      "grid grid-cols-[5.5rem_1fr] items-center gap-2 px-1.5 py-1",
                      i % 2 === 1 && "bg-muted/30"
                    )}
                  >
                    <dt className="text-[11px] text-muted-foreground">
                      {r.label}
                    </dt>
                    <dd className="min-w-0 truncate">{r.node}</dd>
                  </div>
                ))}
              </dl>
              {wideRows.map((r) => (
                <div key={r.key} className="mt-2 grid gap-1">
                  <span className="text-[11px] text-muted-foreground">
                    {r.label}
                  </span>
                  {r.node}
                </div>
              ))}
              {loading && <Loading className="mt-1 min-h-16" />}
            </div>
            {target?.pinned && (
              <div className="shrink-0">{renderActions?.(ctx.tile)}</div>
            )}
          </>
        )}
      </PopoverContent>
    </Popover>
  )
}

/** The card to draw. A hover shows none while editing (the name is on the
 * plan, a click opens the inspector, and a card would cover what is being
 * moved), nor for the tile whose detail panel is open. A pinned one was
 * asked for and always shows. */
export function shownCard(
  target: HoverTarget | null,
  editing: boolean,
  panelTileId?: string | null
): HoverTarget | null {
  if (!target || target.pinned) return target
  return editing || target.tile.id === panelTileId ? null : target
}

/**
 * Hover/pin state for the popover, with the open delay.
 *
 * Kept here so the page just forwards the canvas's `onHoverTile` and clicks.
 */
export function useTilePopover(delayMs = 250) {
  const [target, setTarget] = useState<HoverTarget | null>(null)
  const timer = useRef<number | null>(null)
  // Mirrors target.pinned. A ref (not state) so the hover handler and the
  // pending timer both read the CURRENT value without re-subscribing.
  const pinned = useRef(false)
  // The last tile+point the pointer entered, recorded immediately (before the
  // open delay). A click is always preceded by a pointerenter on that tile, so
  // this is where `pinCurrent()` gets its coords - the canvas's select callback
  // only carries an id.
  const lastHover = useRef<HoverTarget | null>(null)

  const clearTimer = () => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current)
      timer.current = null
    }
  }
  useEffect(() => clearTimer, [])

  /** Canvas hover in/out. A pinned popover ignores hover entirely. */
  const onHover = (
    tile: FloorPlanTile | null,
    at: { x: number; y: number; below?: boolean } | null
  ) => {
    lastHover.current = tile && at ? { tile, ...at, pinned: false } : null
    if (pinned.current) return
    clearTimer()
    if (!tile || !at) {
      setTarget(null)
      return
    }
    timer.current = window.setTimeout(() => {
      if (pinned.current) return // pinned while we waited
      setTarget({ tile, ...at, pinned: false })
    }, delayMs)
  }

  /** Pin whatever the pointer is currently over - the click path. Returns false
   * when the pointer isn't over a tile (a background click), so the caller can
   * treat that as a dismiss. */
  const pinCurrent = () => {
    const hit = lastHover.current
    if (!hit) return false
    clearTimer()
    pinned.current = true
    setTarget({ ...hit, pinned: true })
    return true
  }

  /** Pin this tile's popover: at the pointer while it is over the tile,
   * else at `at` (the tile on screen - a pick from Find or the Objects
   * list, a callout). Returns false when it has nowhere to anchor. */
  const pinTile = (tile: FloorPlanTile, at?: { x: number; y: number }) => {
    const hit = lastHover.current
    const point = hit?.tile.id === tile.id ? hit : at
    if (!point) return false
    clearTimer()
    pinned.current = true
    setTarget({ ...point, tile, pinned: true })
    return true
  }

  /** Pin this tile's popover at `at`, whatever the 2D pointer last
   * hovered - the 3D room's click, which has its own point. */
  const pinAt = (tile: FloorPlanTile, at: { x: number; y: number }) => {
    clearTimer()
    pinned.current = true
    setTarget({ ...at, tile, pinned: true })
  }

  const close = () => {
    clearTimer()
    pinned.current = false
    setTarget(null)
  }

  return { target, onHover, pinCurrent, pinTile, pinAt, close }
}
