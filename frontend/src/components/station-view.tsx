import { useWhyWrite } from "@/components/change-sets/write-gate"
import {
  Fragment,
  Suspense,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import type {
  CSSProperties,
  KeyboardEvent,
  PointerEvent,
  ReactNode,
} from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"
import { AlertTriangle, Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  Cabinet,
  Device,
  Paginated,
  Station,
  StationMember,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { readableText } from "@/lib/color"
import { lazyChunk } from "@/lib/lazy-chunk"
import { fmtMm } from "@/lib/din-geometry"
import {
  DEFAULT_MODULE_MM,
  STRIP_MARGIN_MM,
  captionsFit,
  invalidateStationViews,
  moveInOrder,
  stationCabinet,
  stationNotices,
  stationPlate,
  stationStrip,
  stripDevices,
} from "@/lib/stations"
import type { StationStrip } from "@/lib/stations"
import { useUrlTab } from "@/lib/use-url-tab"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { CabinetDeviceBodies } from "@/components/cabinet-devices"
import { CabinetElevation, plateView } from "@/components/cabinet-elevation"
import { CabinetFaceplates } from "@/components/cabinet-faceplates"
import { buildStationSlotColumns } from "@/components/columns/station-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { PanelRow, PanelShell } from "@/components/map-panel"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { StationAddModuleDialog } from "@/components/station-add-module-dialog"
import { StatusBadge } from "@/components/status-badge"
import { HScroll } from "@/components/table-scroll"

// The 3D view - three.js and all - in its own chunk, as on the cabinet page.
const CabinetScene = lazyChunk(() => import("@/components/cabinet-scene"))
const StationScene = lazyChunk(() => import("@/components/station-scene"))

const VIZ = ["front", "schematic", "3d"] as const
type Viz = (typeof VIZ)[number]

/** Screen pixels per mm the Front view never goes under or over. */
const MIN_PX_PER_MM = 1.4
const MAX_PX_PER_MM = 4
/** The tallest the Front view's modules draw, px: about as tall as the 3D
 * view, whatever the width. */
const MAX_BODY_PX = 400
/** Schematic blocks, px: as wide as the longest caption, within these. */
const MIN_BLOCK_W = 88
const MAX_BLOCK_W = 150
const BLOCK_H = 132
const BLOCK_GAP = 4
/** One tooltip at a time: a fading one would still be up when the pointer is
 * on the next module. */
const NO_FADE = "animate-none!"
/** Travel before a press drags, px. */
const DRAG_SLOP_PX = 4

/** The station's members as device rows, for their photos and faces. */
export function useStationDevices(stationId: string) {
  return useQuery({
    queryKey: ["station-members", stationId],
    queryFn: () =>
      api<Paginated<Device>>(
        `/api/devices/?station=${stationId}&page_size=500`
      ),
  })
}

/**
 * A station drawn three ways - Front (as it hangs, photos and live ports),
 * Schematic (one block per slot, coloured by role, with its I/O) and 3D (its
 * cabinet, cut to its modules, or the station by itself) - over its Slots
 * table. Drag a module sideways
 * to renumber; Undo is on the toast. Click a module for its panel; the
 * dashed slot at the end adds one.
 */
export function StationView({
  station,
  canEdit,
}: {
  station: Station
  canEdit: boolean
}) {
  const qc = useQueryClient()
  const [viz, setViz] = useUrlTab<Viz>("front", "viz", VIZ)
  const [adding, setAdding] = useState(false)
  const [picked, setPicked] = useState<string | null>(null)
  const devicesQ = useStationDevices(station.id)
  const members = useMemo(() => station.members ?? [], [station.members])
  const byId = useMemo(
    () => new Map((devicesQ.data?.results ?? []).map((d) => [d.id, d])),
    [devicesQ.data]
  )
  const layout = station.layout
  const notices = stationNotices(layout)
  const order = members.map((m) => m.id)

  const reorder = useMutation({
    mutationFn: (next: string[]) =>
      api<Station>(`/api/stations/${station.id}/reorder/`, {
        method: "POST",
        body: JSON.stringify({ order: next }),
      }),
    onSuccess: (saved) => {
      qc.setQueryData(["station", station.id], saved)
      invalidateStationViews(qc)
    },
    onError: (err) => apiErrorToast(err),
  })
  const move = (id: string, to: number) => {
    const next = moveInOrder(order, id, to)
    if (next.join() === order.join()) return
    const before = order
    reorder.mutate(next, {
      onSuccess: () =>
        toast.success("Slots renumbered", {
          action: { label: "Undo", onClick: () => reorder.mutate(before) },
        }),
    })
  }

  const railAction = useMutation({
    mutationFn: (path: "match-rail" | "rearrange-rail") =>
      api<Station>(`/api/stations/${station.id}/${path}/`, { method: "POST" }),
    onSuccess: (saved, path) => {
      qc.setQueryData(["station", station.id], saved)
      invalidateStationViews(qc)
      toast.success(
        path === "match-rail" ? "Slots match the rail" : "Rail rearranged"
      )
    },
    onError: (err) => apiErrorToast(err),
  })

  const selected = members.find((m) => m.id === picked) ?? null
  const panel = selected && (
    <MemberPanel
      station={station}
      member={selected}
      canEdit={canEdit}
      onClose={() => setPicked(null)}
    />
  )
  const fixed = !!useWhyWrite("POST /api/stations/{}/reorder/")
  const draggable =
    canEdit && !fixed && !reorder.isPending && members.length > 1

  return (
    <section className="grid min-w-0 grid-cols-[minmax(0,1fr)]">
      <div className="min-w-0 rounded-lg border border-border bg-card p-4">
        <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2">
          <SegmentedTabs<Viz>
            value={viz}
            onValueChange={setViz}
            items={[
              { value: "front", label: "Front" },
              { value: "schematic", label: "Schematic" },
              { value: "3d", label: "3D" },
            ]}
          />
          {notices.map((n) => (
            <Badge key={n.kind} variant="warning">
              <AlertTriangle /> {n.text}
            </Badge>
          ))}
          {canEdit && layout?.rails === 1 && !layout.order && (
            <div className="flex items-center gap-1">
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    writes="POST /api/stations/{}/{}/"
                    size="sm"
                    variant="outline"
                    className="h-7"
                    disabled={railAction.isPending}
                    onClick={() => railAction.mutate("match-rail")}
                  >
                    Match rail
                  </Button>
                </TooltipTrigger>
                <TooltipContent variant="panel">
                  Renumber slots left to right
                </TooltipContent>
              </Tooltip>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    writes="POST /api/stations/{}/{}/"
                    size="sm"
                    variant="outline"
                    className="h-7"
                    disabled={railAction.isPending || layout.loose > 0}
                    onClick={() => railAction.mutate("rearrange-rail")}
                  >
                    Rearrange rail
                  </Button>
                </TooltipTrigger>
                <TooltipContent variant="panel">
                  Move modules into slot order
                </TooltipContent>
              </Tooltip>
            </div>
          )}
          {canEdit && (
            <Button
              size="sm"
              variant="outline"
              className="ml-auto h-7"
              onClick={() => setAdding(true)}
            >
              <Plus /> Add module
            </Button>
          )}
        </div>
        <div className="relative">
          {devicesQ.isLoading ? (
            <Loading />
          ) : devicesQ.isError ? (
            <QueryError error={devicesQ.error} />
          ) : viz === "front" ? (
            <StationFront
              station={station}
              members={members}
              devices={byId}
              canEdit={canEdit}
              draggable={draggable}
              picked={picked}
              onPick={setPicked}
              onMove={move}
              onAdd={() => setAdding(true)}
            />
          ) : viz === "schematic" ? (
            <StationSchematic
              members={members}
              canEdit={canEdit}
              draggable={draggable}
              picked={picked}
              onPick={setPicked}
              onMove={move}
              onAdd={() => setAdding(true)}
            />
          ) : (
            <Station3D
              station={station}
              devices={byId}
              canEdit={canEdit}
              picked={picked}
              onPick={setPicked}
              onAdd={() => setAdding(true)}
              panel={panel}
            />
          )}
          {viz !== "3d" && panel}
        </div>
      </div>
      {canEdit && (
        <StationAddModuleDialog
          station={station}
          open={adding}
          onOpenChange={setAdding}
        />
      )}
    </section>
  )
}

// ── dragging a module along the strip ──────────────────────────────────────

interface Drag {
  id: string
  pointerId: number
  startX: number
  dx: number
  moved: boolean
}

interface SlotBox {
  id: string
  x: number
  width: number
}

/** Where a module dragged `dx` px lands: its index among the others. */
function dropIndex(slots: SlotBox[], id: string, dx: number): number {
  const from = slots.findIndex((s) => s.id === id)
  if (from < 0) return -1
  const centre = slots[from].x + slots[from].width / 2 + dx
  const rest = slots.filter((s) => s.id !== id)
  const at = rest.findIndex((s) => centre < s.x + s.width / 2)
  return at < 0 ? rest.length : at
}

/** Pointer handling shared by Front and Schematic: a press picks, a drag
 * sideways moves the module to the slot boundary nearest it. Alt+Arrow
 * moves one slot from the keyboard. `slots` are screen px, left to right. */
function useSlotDrag(
  slots: SlotBox[],
  enabled: boolean,
  onPick: (id: string) => void,
  onMove: (id: string, to: number) => void
) {
  const [drag, setDrag] = useState<Drag | null>(null)
  const target = drag?.moved ? dropIndex(slots, drag.id, drag.dx) : -1
  const handlers = (id: string) => ({
    onPointerDown: (e: PointerEvent<HTMLElement>) => {
      if (e.button !== 0) return
      if (enabled) e.currentTarget.setPointerCapture(e.pointerId)
      setDrag({
        id,
        pointerId: e.pointerId,
        startX: e.clientX,
        dx: 0,
        moved: false,
      })
    },
    onPointerMove: (e: PointerEvent<HTMLElement>) => {
      if (!enabled || !drag || drag.pointerId !== e.pointerId) return
      const dx = e.clientX - drag.startX
      if (!drag.moved && Math.abs(dx) < DRAG_SLOP_PX) return
      setDrag({ ...drag, dx, moved: true })
    },
    onPointerUp: (e: PointerEvent<HTMLElement>) => {
      if (!drag || drag.pointerId !== e.pointerId) return
      if (drag.moved) {
        const to = dropIndex(slots, drag.id, drag.dx)
        if (to >= 0) onMove(drag.id, to)
      } else onPick(drag.id)
      setDrag(null)
    },
    onPointerCancel: () => setDrag(null),
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault()
        onPick(id)
        return
      }
      if (!enabled || !e.altKey) return
      const from = slots.findIndex((s) => s.id === id)
      if (e.key === "ArrowLeft" && from > 0) {
        e.preventDefault()
        onMove(id, from - 1)
      } else if (e.key === "ArrowRight" && from < slots.length - 1) {
        e.preventDefault()
        onMove(id, from + 1)
      }
    },
  })
  let marker: number | null = null
  if (drag && target >= 0) {
    const rest = slots.filter((s) => s.id !== drag.id)
    if (rest.length > 0)
      marker =
        target < rest.length
          ? rest[target].x
          : rest[rest.length - 1].x + rest[rest.length - 1].width
  }
  return { drag, handlers, marker }
}

/** The module on hover: its name, status and type, then its numbers. */
function MemberHover({ member: m }: { member: StationMember }) {
  const rows: [string, string][] = [
    ["Order number", m.device_type?.part_number ?? ""],
    ["Serial", m.serial_number],
    ["Firmware", m.software_version],
    ["I/O", m.device_type?.io_summary ?? ""],
  ]
  return (
    <div className="grid gap-1">
      <div className="flex items-center gap-2 font-medium whitespace-nowrap">
        {m.name}
        {m.is_controller && <Badge variant="secondary">Controller</Badge>}
        {m.status && <StatusBadge status={m.status} />}
      </div>
      {m.device_type && (
        <span className="text-muted-foreground">{m.device_type.name}</span>
      )}
      <dl className="grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5">
        {rows
          .filter(([, v]) => v)
          .map(([label, value]) => (
            <Fragment key={label}>
              <dt className="whitespace-nowrap text-muted-foreground">
                {label}
              </dt>
              <dd className="font-mono">{value}</dd>
            </Fragment>
          ))}
      </dl>
    </div>
  )
}

/** The space under a module its caption is centred in, and the same where
 * the captions don't fit. */
const CAPTION_SLOT = "absolute flex justify-center"
const CAPTION_HIDDEN = "invisible h-0 overflow-hidden"

/** Under a module: its name, the Controller mark, its status pill. */
function MemberCaption({ member: m }: { member: StationMember }) {
  return (
    <div
      data-caption
      className="flex w-max flex-none flex-col items-center gap-1 pt-1.5"
    >
      <span className="text-xs font-medium whitespace-nowrap">{m.name}</span>
      {m.is_controller && <Badge variant="secondary">Controller</Badge>}
      {m.status && <StatusBadge status={m.status} />}
    </div>
  )
}

/** The dashed slot at the end that adds a module. */
function AddSlot({
  style,
  onAdd,
}: {
  style: CSSProperties
  onAdd: () => void
}) {
  return (
    <Tooltip disableHoverableContent>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label="Add module"
          onClick={onAdd}
          style={style}
          className="absolute flex items-center justify-center rounded-md border-2 border-dashed border-border text-muted-foreground hover:border-primary hover:text-primary focus-visible:border-primary focus-visible:outline-none"
        >
          <Plus className="size-4" />
        </button>
      </TooltipTrigger>
      <TooltipContent variant="panel" className={NO_FADE}>
        Add module
      </TooltipContent>
    </Tooltip>
  )
}

/** An empty station: what to do next. */
function NoModules({
  canEdit,
  onAdd,
}: {
  canEdit: boolean
  onAdd: () => void
}) {
  return (
    <EmptyState title="No modules yet.">
      {canEdit && (
        <Button size="sm" className="mt-3" onClick={onAdd}>
          <Plus /> Add module
        </Button>
      )}
    </EmptyState>
  )
}

/** A slot's body over the drawing: hover card, picked ring, drag. */
function SlotButton({
  member: m,
  style,
  draggable,
  dragging,
  picked,
  showHover,
  handlers,
  className,
  children,
}: {
  member: StationMember
  style: CSSProperties
  draggable: boolean
  dragging: boolean
  picked: boolean
  showHover: boolean
  handlers: ReturnType<ReturnType<typeof useSlotDrag>["handlers"]>
  className?: string
  children?: ReactNode
}) {
  return (
    <Tooltip disableHoverableContent>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={`Slot ${m.slot}: ${m.name}`}
          {...handlers}
          className={cn(
            "absolute outline-none",
            draggable ? "cursor-grab" : "cursor-pointer",
            dragging && "z-10 cursor-grabbing",
            picked
              ? "ring-2 ring-primary"
              : "hover:ring-1 hover:ring-foreground/50 focus-visible:ring-2 focus-visible:ring-primary",
            className
          )}
          style={style}
        >
          {children}
        </button>
      </TooltipTrigger>
      {showHover && (
        <TooltipContent
          variant="panel"
          side="top"
          className={cn(NO_FADE, "max-w-md")}
        >
          <MemberHover member={m} />
        </TooltipContent>
      )}
    </Tooltip>
  )
}

/** A column's width, followed as it resizes. */
function useColumnWidth(): [(el: HTMLDivElement | null) => void, number] {
  const [width, setWidth] = useState(0)
  const observer = useRef<ResizeObserver | null>(null)
  const ref = (el: HTMLDivElement | null) => {
    observer.current?.disconnect()
    if (!el) return
    const read = () => setWidth(el.getBoundingClientRect().width)
    read()
    if (typeof ResizeObserver === "undefined") return
    observer.current = new ResizeObserver(read)
    observer.current.observe(el)
  }
  return [ref, width]
}

/** The width each module's caption wants, px, in slot order: what decides
 * whether they fit side by side. Put `ref` on the element that holds them;
 * a caption that doesn't fit is only hidden, so it can be measured again. */
function useCaptionWidths(): [(el: HTMLDivElement | null) => void, number[]] {
  const holder = useRef<HTMLDivElement | null>(null)
  const [widths, setWidths] = useState<number[]>([])
  const read = () => {
    const found = Array.from(
      holder.current?.querySelectorAll<HTMLElement>("[data-caption]") ?? [],
      (el) => el.offsetWidth
    )
    setWidths((was) => (was.join() === found.join() ? was : found))
  }
  // After every render: a name or a status may have changed.
  useLayoutEffect(read)
  // And once the font they are drawn in has loaded.
  useLayoutEffect(() => {
    void (document as Partial<Document>).fonts?.ready.then(read)
  }, [])
  const ref = (el: HTMLDivElement | null) => {
    holder.current = el
  }
  return [ref, widths]
}

// ── Front ───────────────────────────────────────────────────────────────────

function StationFront({
  station,
  members,
  devices,
  canEdit,
  draggable,
  picked,
  onPick,
  onMove,
  onAdd,
}: {
  station: Station
  members: StationMember[]
  devices: Map<string, Device>
  canEdit: boolean
  draggable: boolean
  picked: string | null
  onPick: (id: string) => void
  onMove: (id: string, to: number) => void
  onAdd: () => void
}) {
  const strip: StationStrip = useMemo(
    () => stationStrip(members, devices, station.layout, DEFAULT_MODULE_MM),
    [members, devices, station.layout]
  )
  const drawn = useMemo(() => stripDevices(strip), [strip])
  // Ports are read off a type: a module without one is its body only.
  const faces = useMemo(() => drawn.filter((d) => d.device_type?.id), [drawn])
  const [columnRef, width] = useColumnWidth()
  const plateW = strip.length + 2 * STRIP_MARGIN_MM
  const plateH = strip.height + 2 * STRIP_MARGIN_MM
  const frame = plateView(plateW, plateH)
  const px = Math.max(
    MIN_PX_PER_MM,
    Math.min(
      MAX_PX_PER_MM,
      (width || 640) / frame.w,
      MAX_BODY_PX / strip.height
    )
  )
  const sx = (mm: number) => (STRIP_MARGIN_MM + mm - frame.x) * px
  const top = (STRIP_MARGIN_MM - frame.y) * px
  const bodyH = strip.height * px
  // Slot numbers and captions stand clear of the plate's edges.
  const plateTop = -frame.y * px
  const plateBottom = plateTop + plateH * px
  const rail = strip.rail
  const slots: SlotBox[] = strip.slots.map((s) => ({
    id: s.member.id,
    x: sx(s.x),
    width: s.width * px,
  }))
  const { drag, handlers, marker } = useSlotDrag(
    slots,
    draggable,
    onPick,
    onMove
  )

  const [captionsRef, widths] = useCaptionWidths()
  const captions = captionsFit(
    widths,
    slots.map((s) => s.width)
  )

  if (members.length === 0) return <NoModules canEdit={canEdit} onAdd={onAdd} />

  return (
    <div ref={columnRef}>
      <HScroll label="Station">
        <div
          className={cn(
            "relative mx-auto w-max pt-5 select-none",
            captions && "pb-20"
          )}
        >
          <div ref={captionsRef} className="relative">
            <CabinetElevation
              width={plateW}
              height={plateH}
              rails={[{ key: rail.id, ...rail }]}
              railLabels={false}
              pxPerMm={px}
            >
              <CabinetDeviceBodies
                rails={[rail]}
                devices={drawn}
                names={false}
                railTags={false}
                interactive={false}
              />
            </CabinetElevation>
            <CabinetFaceplates
              rails={[rail]}
              devices={faces}
              frame={{ x: frame.x, y: frame.y, pxPerMm: px }}
              mode="images"
              labels={false}
            />
            {strip.slots.map((s, i) => {
              const m = s.member
              const { x: left, width: w } = slots[i]
              const dragging = !!drag?.moved && drag.id === m.id
              return (
                <Fragment key={m.id}>
                  <span
                    className="num absolute text-center text-[11px] text-muted-foreground"
                    style={{ left, width: w, top: plateTop - 18 }}
                  >
                    {m.slot}
                  </span>
                  <SlotButton
                    member={m}
                    handlers={handlers(m.id)}
                    draggable={draggable}
                    dragging={dragging}
                    picked={picked === m.id}
                    showHover={!drag?.moved && picked !== m.id}
                    className={cn("rounded-[2px]", dragging && "bg-primary/10")}
                    style={{
                      left,
                      width: w,
                      top,
                      height: bodyH,
                      transform: dragging
                        ? `translateX(${drag.dx}px)`
                        : undefined,
                    }}
                  />
                  <div
                    className={cn(CAPTION_SLOT, !captions && CAPTION_HIDDEN)}
                    style={{ left, width: w, top: plateBottom }}
                  >
                    <MemberCaption member={m} />
                  </div>
                </Fragment>
              )
            })}
            {marker != null && (
              <span
                aria-hidden
                className="absolute w-0.5 bg-primary"
                style={{ left: marker - 1, top: top - 4, height: bodyH + 8 }}
              />
            )}
            {canEdit && (
              <AddSlot
                onAdd={onAdd}
                style={{
                  left: sx(strip.add.x) + 4,
                  width: strip.add.width * px - 8,
                  top,
                  height: bodyH,
                }}
              />
            )}
          </div>
        </div>
      </HScroll>
    </div>
  )
}

// ── Schematic ───────────────────────────────────────────────────────────────

function StationSchematic({
  members,
  canEdit,
  draggable,
  picked,
  onPick,
  onMove,
  onAdd,
}: {
  members: StationMember[]
  canEdit: boolean
  draggable: boolean
  picked: string | null
  onPick: (id: string) => void
  onMove: (id: string, to: number) => void
  onAdd: () => void
}) {
  const sorted = [...members].sort((a, b) => a.slot - b.slot)
  const [captionsRef, widths] = useCaptionWidths()
  const blockW = Math.min(
    MAX_BLOCK_W,
    Math.max(MIN_BLOCK_W, ...widths.map((w) => w + 8))
  )
  const captions = captionsFit(
    widths,
    widths.map(() => blockW)
  )
  const slots: SlotBox[] = sorted.map((m, i) => ({
    id: m.id,
    x: i * (blockW + BLOCK_GAP),
    width: blockW,
  }))
  const { drag, handlers, marker } = useSlotDrag(
    slots,
    draggable,
    onPick,
    onMove
  )
  if (members.length === 0) return <NoModules canEdit={canEdit} onAdd={onAdd} />
  const total = slots.length * (blockW + BLOCK_GAP) + (canEdit ? blockW : 0)
  return (
    <HScroll label="Schematic">
      <div
        ref={captionsRef}
        className="relative select-none"
        style={{ width: total, height: 18 + BLOCK_H + (captions ? 84 : 4) }}
      >
        {sorted.map((m, i) => {
          const fill = m.role?.color || null
          const ink = fill ? readableText(fill) : undefined
          const left = slots[i].x
          const dragging = !!drag?.moved && drag.id === m.id
          return (
            <Fragment key={m.id}>
              <span
                className="num absolute text-center text-[11px] text-muted-foreground"
                style={{ left, width: blockW, top: 0 }}
              >
                {m.slot}
              </span>
              <SlotButton
                member={m}
                handlers={handlers(m.id)}
                draggable={draggable}
                dragging={dragging}
                picked={picked === m.id}
                showHover={!drag?.moved && picked !== m.id}
                className={cn(
                  "flex flex-col items-center justify-between overflow-hidden rounded-md border px-1 py-2 text-center",
                  fill ? "border-transparent" : "border-border bg-muted",
                  dragging && "opacity-80"
                )}
                style={{
                  left,
                  top: 18,
                  width: blockW,
                  height: BLOCK_H,
                  background: fill ?? undefined,
                  color: ink,
                  transform: dragging ? `translateX(${drag.dx}px)` : undefined,
                }}
              >
                <span className="text-xs font-semibold">
                  {m.role?.name ?? ""}
                </span>
                <span className="text-[11px] leading-tight break-words">
                  {m.device_type?.io_summary || m.device_type?.name || ""}
                </span>
              </SlotButton>
              <div
                className={cn(CAPTION_SLOT, !captions && CAPTION_HIDDEN)}
                style={{ left, width: blockW, top: 18 + BLOCK_H }}
              >
                <MemberCaption member={m} />
              </div>
            </Fragment>
          )
        })}
        {marker != null && (
          <span
            aria-hidden
            className="absolute w-0.5 bg-primary"
            style={{
              left: marker - BLOCK_GAP / 2 - 1,
              top: 14,
              height: BLOCK_H + 8,
            }}
          />
        )}
        {canEdit && (
          <AddSlot
            onAdd={onAdd}
            style={{
              left: slots.length * (blockW + BLOCK_GAP),
              top: 18,
              width: blockW,
              height: BLOCK_H,
            }}
          />
        )}
      </div>
    </HScroll>
  )
}

// ── 3D ──────────────────────────────────────────────────────────────────────

/** The station in 3D: its cabinet cut to its modules where they all hang in
 * one, else the station by itself on a rail - also when the cabinet can't be
 * read. */
function Station3D({
  station,
  devices,
  canEdit,
  picked,
  onPick,
  onAdd,
  panel,
}: {
  station: Station
  devices: Map<string, Device>
  canEdit: boolean
  picked: string | null
  onPick: (id: string | null) => void
  onAdd: () => void
  /** The picked module's panel. */
  panel: ReactNode
}) {
  const cabinetId = stationCabinet(station)
  const q = useQuery({
    queryKey: ["cabinet", cabinetId],
    queryFn: () => api<Cabinet>(`/api/cabinets/${cabinetId}/`),
    enabled: !!cabinetId,
    retry: false,
  })
  const members = useMemo(() => station.members ?? [], [station.members])
  const only = useMemo(() => new Set(members.map((m) => m.id)), [members])
  const plate = useMemo(
    () => stationPlate(stationStrip(members, devices, station.layout)),
    [members, devices, station.layout]
  )
  const loading = <Loading className="aspect-[4/3] h-auto max-h-[28rem]" />
  if (members.length === 0) return <NoModules canEdit={canEdit} onAdd={onAdd} />
  if (cabinetId && q.isLoading) return loading
  return (
    <Suspense fallback={loading}>
      {q.data ? (
        <CabinetScene cabinet={q.data} only={only} doorless />
      ) : (
        <StationScene
          stationId={station.id}
          name={station.name}
          plate={plate}
          picked={picked}
          onPick={onPick}
          tip={(id) => {
            const m = members.find((x) => x.id === id)
            return m && <MemberHover member={m} />
          }}
        >
          {panel}
        </StationScene>
      )}
    </Suspense>
  )
}

// ── the picked module's panel ───────────────────────────────────────────────

/** Take a module out of its station: it stays a device, its slot cleared. */
function useTakeOut(station: Station, after?: () => void) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (m: StationMember) =>
      api<Device>(`/api/devices/${m.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ station_id: null }),
      }),
    onSuccess: (_, m) => {
      invalidateStationViews(qc)
      toast.success(`${m.name} taken out of ${station.name}`)
      after?.()
    },
    onError: (err) => apiErrorToast(err),
  })
}

function MemberPanel({
  station,
  member: m,
  canEdit,
  onClose,
}: {
  station: Station
  member: StationMember
  canEdit: boolean
  onClose: () => void
}) {
  const takeOut = useTakeOut(station, onClose)
  const rail =
    m.din_rail && m.cabinet
      ? `${m.cabinet.name} ${m.din_rail.label}${
          m.din_offset_mm != null ? ` @ ${fmtMm(m.din_offset_mm)} mm` : ""
        }`
      : "-"
  return (
    <PanelShell
      label="Module"
      title={m.name}
      onClose={onClose}
      footer={
        <div className="flex items-center gap-2">
          <Button size="sm" asChild>
            <Link to="/devices/$id" params={{ id: m.id }}>
              Open device
            </Link>
          </Button>
          {canEdit && !m.is_controller && (
            <Button
              size="sm"
              variant="ghost"
              disabled={takeOut.isPending}
              onClick={() => takeOut.mutate(m)}
            >
              {takeOut.isPending ? "Taking out…" : "Take out"}
            </Button>
          )}
        </div>
      }
    >
      <PanelRow label="Slot">
        <span className="num">{m.slot}</span>
      </PanelRow>
      <PanelRow label="Type">
        {m.device_type ? (
          <Link
            to="/device-types/$id"
            params={{ id: m.device_type.id }}
            className="link"
          >
            {m.device_type.name}
          </Link>
        ) : (
          "-"
        )}
      </PanelRow>
      <PanelRow label="Order number">
        <span className="font-mono">{m.device_type?.part_number || "-"}</span>
      </PanelRow>
      <PanelRow label="Serial">
        <span className="font-mono">{m.serial_number || "-"}</span>
      </PanelRow>
      <PanelRow label="Firmware">
        <span className="font-mono">{m.software_version || "-"}</span>
      </PanelRow>
      <PanelRow label="Status">
        {m.status ? <StatusBadge status={m.status} /> : "-"}
      </PanelRow>
      <PanelRow label="I/O">{m.device_type?.io_summary || "-"}</PanelRow>
      <PanelRow label="Rail">{rail}</PanelRow>
    </PanelShell>
  )
}

// ── Slots table ─────────────────────────────────────────────────────────────

/** The station's slots as a table: one row per module, in slot order. */
export function StationSlots({
  station,
  canEdit,
}: {
  station: Station
  canEdit: boolean
}) {
  const takeOut = useTakeOut(station)
  const { mutate } = takeOut
  const columns = useMemo<ColumnDef<StationMember>[]>(
    () =>
      buildStationSlotColumns({
        actions: canEdit
          ? {
              editTo: "/devices/$id/edit",
              editParams: (m) => ({ id: m.id }),
              canEdit: () => true,
              onDelete: (m) => mutate(m),
              deleteLabel: "Take out",
              canDelete: (m) => !m.is_controller,
            }
          : undefined,
      }),
    [canEdit, mutate]
  )
  return (
    <section>
      <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
        Slots
      </h2>
      <DataTable
        data={station.members ?? []}
        columns={columns}
        flexColumn="name"
        embedded
        tableId="station-slots"
      />
    </section>
  )
}
