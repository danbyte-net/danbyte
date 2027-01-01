import {
  createFileRoute,
  Link,
  useNavigate,
  useSearch,
} from "@tanstack/react-router"
import { lookKvRows } from "@/components/rack-look-fields"
import { useUrlTab } from "@/lib/use-url-tab"
import { ShowOnFloorPlan } from "@/components/show-on-floor-plan"
import { PrintLabelMenuItem } from "@/components/print-label-button"
import { useRackSyncType } from "@/components/rack-sync-type-button"
import { useRackMove } from "@/components/rack-move-dialog"
import { useQuery } from "@tanstack/react-query"
import { Minus, Plus } from "lucide-react"
import {
  Suspense,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import { type ColumnDef } from "@tanstack/react-table"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { Device, PortCountRow, Rack, RackPortState } from "@/lib/api"
import { WITH_PORTS } from "@/lib/port-utilization"
import { portsUsed, useRackPortState } from "@/lib/rack-port-state"
import { TagList } from "@/components/cells/tag-list"
import { ColorBadge } from "@/components/cells/color-badge"
import { RoomCell } from "@/components/cells/room-cell"
import { CoolingFigure, PowerFigure } from "@/components/cells/power-figure"
import { CoolingMethodText } from "@/components/cells/cooling-cell"
import { Badge } from "@/components/ui/badge"
import { DataTable, SortHeader } from "@/components/data-table"
import { buildDeviceColumns } from "@/components/columns/device-columns"
import { CustomFieldValues } from "@/components/custom-field-display"
import { ObjectImages } from "@/components/object-images"
import { ObjectDocuments } from "@/components/object-documents"
import {
  EmbeddedCoolingFeedTable,
  EmbeddedPowerFeedTable,
} from "@/components/embedded-tables"
import { QueryError } from "@/components/query-error"
import { RackDeleteDialog } from "@/components/rack-delete-dialog"
import { RackElevation } from "@/components/rack-elevation"
import { cn } from "@/lib/utils"
import {
  RackPathwaysPane,
  usePathwayCount,
} from "@/components/rack-pathways-pane"
import type { RackDisplayMode, RackShow } from "@/components/rack-elevation"
import { StatusBadge } from "@/components/status-badge"
import { KvCard, dash, mono, type KvRow } from "@/components/kv-card"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { RECORDS } from "@/lib/tab-groups"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { HScroll } from "@/components/table-scroll"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { BarIconButton } from "@/components/map-toolbar"
import { DrawingDisplayMenu } from "@/components/drawing-display-menu"
import { setLivePortsShown, useLivePortsShown } from "@/lib/live-ports-pref"
import {
  setRackPathwaysShown,
  useRackPathwaysShown,
} from "@/lib/rack-pathways-pref"
import { setCableWaysFill, useCableWaysFill } from "@/lib/cable-ways-pref"
import { PathwayPanel } from "@/components/rack-pathway-layer"
import type { PathwayTarget } from "@/components/rack-pathway-layer"
import { RackExportMenu } from "@/components/rack-export-menu"
import { Loading } from "@/components/loading"
import { useListCount } from "@/lib/use-list-count"
import { useMe } from "@/lib/use-me"
import { lazyChunk } from "@/lib/lazy-chunk"

export const Route = createFileRoute("/racks/$id")({
  component: RackDetail,
})

function RackDetail() {
  const { id } = Route.useParams()
  const rack = useQuery({
    queryKey: ["rack", id],
    queryFn: () => api<Rack>(`/api/racks/${id}/`),
  })
  if (rack.isLoading) return <Loading />
  if (rack.isError)
    return (
      <div className="p-6">
        <QueryError error={rack.error} />
      </div>
    )
  if (!rack.data) return null
  return <RackDetailBody rack={rack.data} />
}

function RackDetailBody({ rack: r }: { rack: Rack }) {
  const [tab, setTab] = useUrlTab<
    | "overview"
    | "devices"
    | "power"
    | "cooling"
    | "documents"
    | "pathways"
    | "journal"
    | "history"
  >("overview")
  const { canDo } = useMe()
  const nav = useNavigate()
  const [deleting, setDeleting] = useState<Rack | null>(null)
  const openDelete = useCallback(() => setDeleting(r), [r])
  const powerFeeds = useListCount(
    ["embedded-power-feeds", "rack", r.id],
    `/api/power-feeds/?rack=${r.id}`,
    canDo("powerfeed", "view")
  )
  const coolingFeeds = useListCount(
    ["embedded-cooling-feeds", "rack", r.id],
    `/api/cooling-feeds/?rack=${r.id}`,
    canDo("coolingfeed", "view")
  )
  const pathways = usePathwayCount({ rackId: r.id })
  const syncType = useRackSyncType(r)
  const move = useRackMove(r)
  const goBack = useCallback(() => nav({ to: "/racks" }), [nav])

  return (
    <DetailShell
      backTo="/racks"
      backLabel="Racks"
      title={r.name}
      presence={{ type: "rack", id: r.id }}
      edit={
        canDo("rack", "change") && (
          <EditButton to="/racks/$id/edit" params={{ id: r.id }} />
        )
      }
      actions={<ShowOnFloorPlan rackId={r.id} />}
      exports={
        <PrintLabelMenuItem objectType="rack" ids={[r.id]} siteId={r.site.id} />
      }
      more={
        (syncType.item || move.item) && (
          <>
            {syncType.item}
            {move.item}
          </>
        )
      }
      remove={canDo("rack", "delete") && <DeleteButton onClick={openDelete} />}
      hero={
        <DetailHero
          title={r.name}
          badges={<StatusBadge status={r.status} />}
          subtitle={
            r.facility_id && <span className="font-mono">{r.facility_id}</span>
          }
          tags={r.tags.length > 0 && <TagList tags={r.tags} listTo="/racks" />}
          description={r.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "devices", label: "Devices", count: r.device_count },
        { value: "power", label: "Power feeds", count: powerFeeds },
        { value: "cooling", label: "Cooling feeds", count: coolingFeeds },
        { value: "pathways", label: "Pathways", count: pathways },
        {
          value: "documents",
          label: "Documents",
          group: RECORDS,
          count: r.document_count,
        },
        { value: "journal", label: "Journal", group: RECORDS },
        { value: "history", label: "Change log", group: RECORDS },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <RackOverview rack={r} />
      </DetailTab>
      <DetailTab value="devices">
        <div className="flex flex-col gap-8 lg:flex-row lg:items-start">
          <RackElevation rack={r} scale={0.6} draggable />
          <div className="min-w-0 flex-1">
            <RackDevicesPane
              rackId={r.id}
              mismatched={r.cooling?.mismatched ?? 0}
              liquid={!!r.cooling_capability && r.cooling_capability !== "air"}
            />
          </div>
        </div>
      </DetailTab>
      <DetailTab value="power">
        <EmbeddedPowerFeedTable
          filter={{ rack: r.id }}
          omitRack
          emptyText="No feeds deliver power to this rack yet."
          searchable={false}
        />
      </DetailTab>
      <DetailTab value="cooling">
        <EmbeddedCoolingFeedTable
          filter={{ rack: r.id }}
          omitRack
          emptyText="No feeds cool this rack yet."
          searchable={false}
        />
      </DetailTab>
      <DetailTab value="documents">
        <ObjectDocuments objectType="api.rack" objectId={r.id} />
      </DetailTab>
      <DetailTab value="pathways">
        <RackPathwaysPane rackId={r.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.rack" objectId={r.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.rack" objectId={r.id} />
      </DetailTab>

      <RackDeleteDialog
        rack={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
      {syncType.dialog}
      {move.dialog}
    </DetailShell>
  )
}

const COOLING_FILTERS = ["all", "mismatched", "unconnected"] as const
type CoolingFilter = (typeof COOLING_FILTERS)[number]

// The device list filter behind each cooling filter.
const COOLING_QUERY: Record<CoolingFilter, string> = {
  all: "",
  // Blades in its chassis count too (#469).
  mismatched: "&cooling_mismatch=1&bay_children=1",
  unconnected: "&cooling_unconnected=1",
}

function RackDevicesPane({
  rackId,
  mismatched,
  liquid,
}: {
  rackId: string
  /** Devices whose cooling the rack does not take (#434). */
  mismatched: number
  /** The rack has a liquid loop or a tank - offer the unconnected filter. */
  liquid: boolean
}) {
  // The devices the rack's cooling capability does not take, offered while
  // there are any - or while a link asked for them (`?cooling=mismatched`).
  const [cooling, setCooling] = useUrlTab<CoolingFilter>(
    "all",
    "cooling",
    COOLING_FILTERS
  )
  const onlyMismatched = cooling === "mismatched"
  const q = useQuery({
    queryKey:
      cooling === "all"
        ? ["rack-devices", rackId]
        : ["rack-devices", rackId, `cooling-${cooling}`],
    queryFn: () =>
      apiAll<Device>(`/api/devices/?rack=${rackId}${COOLING_QUERY[cooling]}`),
  })
  const rows = q.data?.results ?? []
  const columns = useMemo<ColumnDef<Device>[]>(() => {
    // Shared name + status from the device factory; the rack placement columns
    // (position, face, height) are this pane's own and sit between them.
    const [name, status, coolingColumn] = buildDeviceColumns({
      include: ["name", "status", "cooling"],
    })
    return [
      name,
      {
        id: "position",
        accessorKey: "position",
        header: ({ column }) => <SortHeader column={column} label="Position" />,
        // Search reads the position as shown: "U12", or "unracked".
        meta: {
          export: {
            value: (d) => (d.position != null ? `U${d.position}` : "unracked"),
          },
        },
        cell: ({ row }) =>
          row.original.position != null ? (
            <span className="num font-mono text-xs">
              U{row.original.position}
            </span>
          ) : (
            <span className="text-muted-foreground">unracked</span>
          ),
      },
      {
        id: "face",
        accessorKey: "face",
        header: ({ column }) => <SortHeader column={column} label="Face" />,
        cell: ({ row }) =>
          row.original.face ? (
            <span className="text-xs capitalize">{row.original.face}</span>
          ) : (
            <span className="text-muted-foreground">-</span>
          ),
      },
      {
        id: "height",
        accessorKey: "u_height",
        header: ({ column }) => <SortHeader column={column} label="Height" />,
        cell: ({ row }) => (
          <span className="num text-xs">{row.original.u_height}U</span>
        ),
      },
      status,
      // What each device is cooled by - shown while the list is the ones
      // that do not fit.
      ...(cooling !== "all"
        ? [
            {
              ...coolingColumn,
              meta: { ...coolingColumn.meta, defaultHidden: false },
            },
          ]
        : []),
    ]
  }, [cooling])
  const showMismatched = mismatched > 0 || onlyMismatched
  const showUnconnected = liquid || cooling === "unconnected"
  const filter = (showMismatched || showUnconnected) && (
    <SegmentedTabs<CoolingFilter>
      value={cooling}
      onValueChange={setCooling}
      items={[
        { value: "all", label: "All devices" },
        ...(showMismatched
          ? [{ value: "mismatched" as const, label: "Mismatched cooling" }]
          : []),
        ...(showUnconnected
          ? [
              {
                value: "unconnected" as const,
                label: "Liquid-cooled, no intake connected",
              },
            ]
          : []),
      ]}
    />
  )
  let body: React.ReactNode
  if (q.isLoading) body = <Loading />
  else if (q.isError) body = <QueryError error={q.error} />
  else if (rows.length === 0)
    body = (
      <p className="text-sm text-muted-foreground">
        {onlyMismatched
          ? "Every device in this rack fits its cooling."
          : cooling === "unconnected"
            ? "Every liquid-cooled device here has an intake connected."
            : "No devices in this rack."}
      </p>
    )
  else
    body = (
      <DataTable
        // A column set of its own per filter, so each keeps its layout.
        key={cooling}
        data={rows}
        columns={columns}
        flexColumn="name"
        embedded
        searchable
        searchPlaceholder="Search devices…"
      />
    )
  return filter ? (
    <div className="grid gap-3">
      {filter}
      {body}
    </div>
  ) : (
    body
  )
}

/** The rack's attributes, grouped into labelled tables - the detail that used
 * to crowd the page header. Only name, status, facility ID, tags and
 * description stay up top. */
function RackOverview({ rack: r }: { rack: Rack }) {
  const { humanIds } = useMe()
  // Every port in the rack, in one request while the Overview shows: the
  // elevation's live faces read it.
  const portState = useRackPortState(r.id)
  // The Capacity card's Ports and Panel ports: the rack's counted ports
  // split as the racks list, the floor plan and the site's Capacity tab
  // split them (`?include=ports`), so the rack reads one way everywhere.
  const split = useQuery({
    queryKey: ["rack", r.id, WITH_PORTS],
    queryFn: () => api<Rack>(`/api/racks/${r.id}/?include=ports`),
  })
  const portsRow = (row: PortCountRow | null | undefined): React.ReactNode =>
    row ? (
      row.total > 0 ? (
        // The per-device breakdown is the Port utilization page's.
        <Link
          to="/port-utilization"
          search={{ rack: r.id }}
          className="link num"
        >
          {portsUsed(row)} / {row.total}
        </Link>
      ) : (
        dash
      )
    ) : split.isError ? (
      dash
    ) : (
      <span className="text-muted-foreground">…</span>
    )
  const util = r.u_height ? Math.round((r.used_units / r.u_height) * 100) : 0
  const mismatched = r.cooling?.mismatched ?? 0
  const overWeight =
    r.max_weight_kg != null && r.total_weight_kg > r.max_weight_kg
  const rackRows: KvRow[] = [
    ...(humanIds && r.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{r.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Site",
      value: (
        <Link to="/sites/$id" params={{ id: r.site.id }} className="link">
          {r.site.name}
        </Link>
      ),
    },
    {
      label: "Role",
      value: r.role ? (
        <Link to="/rack-roles/$id" params={{ id: r.role.id }} className="link">
          <ColorBadge name={r.role.name} color={r.role.color || undefined} />
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "Rack type",
      value: r.rack_type ? (
        <Link
          to="/rack-types/$id"
          params={{ id: r.rack_type.id }}
          className="link"
        >
          {r.rack_type.manufacturer
            ? `${r.rack_type.manufacturer.name} ${r.rack_type.name}`
            : r.rack_type.name}
        </Link>
      ) : (
        dash
      ),
    },
    { label: "Facility ID", value: mono(r.facility_id) },
    {
      label: "Location",
      value: r.location ? (
        <Link
          to="/locations/$id"
          params={{ id: r.location.id }}
          className="link"
        >
          {r.location.name}
        </Link>
      ) : (
        dash
      ),
    },
    { label: "Room", value: <RoomCell room={r.room} /> },
  ]
  const capacityRows: KvRow[] = [
    { label: "Height", value: <span className="num">{r.u_height}U</span> },
    {
      label: "Devices",
      value: <span className="num">{r.device_count}</span>,
    },
    {
      label: "Used",
      value: (
        <span className="num">
          {r.used_units} U{" "}
          <span className="text-muted-foreground">({util}%)</span>
        </span>
      ),
    },
    {
      label: "Free",
      value: (
        <span className="num">{Math.max(0, r.u_height - r.used_units)} U</span>
      ),
    },
    { label: "Ports", value: portsRow(split.data?.ports) },
    { label: "Panel ports", value: portsRow(split.data?.panel_ports) },
    {
      label: "Power",
      value: <PowerFigure power={r.power} />,
    },
    {
      // Heat load over cooling capacity (#434), read like power.
      label: "Cooling",
      value: <CoolingFigure cooling={r.cooling} />,
    },
    {
      label: "Cooling capability",
      value: (
        <span className="inline-flex items-center gap-2">
          <CoolingMethodText
            value={r.cooling_capability}
            list="cooling_capability"
          />
          {/* Devices placed before the capability was made stricter. */}
          {mismatched > 0 && (
            <Link
              to="/racks/$id"
              params={{ id: r.id }}
              search={{ tab: "devices", cooling: "mismatched" }}
            >
              <Badge variant="warning">{mismatched} mismatched</Badge>
            </Link>
          )}
        </span>
      ),
    },
    {
      label: "Weight",
      value:
        r.total_weight_kg > 0 || r.max_weight_kg != null ? (
          <span
            className={overWeight ? "num font-medium text-destructive" : "num"}
          >
            {r.total_weight_kg} kg
            {r.max_weight_kg != null && ` / ${r.max_weight_kg} kg`}
          </span>
        ) : (
          dash
        ),
    },
  ]
  return (
    <div className="space-y-6">
      {/* The rack gets the wider column, as the cabinet's plate does. */}
      <div className="grid gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,5fr)]">
        <div className="grid content-start gap-6">
          <KvCard title="Rack" rows={rackRows} />
          <CustomFieldValues
            model="rack"
            values={r.custom_fields}
            layout="cards"
          />
          <KvCard title="Capacity" rows={capacityRows} />
          {r.look && (
            <KvCard title="Look" rows={lookKvRows(r.look, r.look.inherited)} />
          )}
        </div>
        <RackFaces rack={r} ports={portState.data} />
      </div>
      <ObjectImages apiBase={`/api/racks/${r.id}`} objectType="rack" />
    </div>
  )
}

/** Paired elevations - front and rear side by side, one shared
 * display-mode toggle. Full-depth devices show hatched on the face they're
 * not mounted on. */
// Zoom presets (px per mm). Names/Images default to a compact fit-on-screen
// scale; Render defaults larger so ports stay legible. Users can zoom in/out.
const ZOOM_STEPS = [0.35, 0.45, 0.6, 0.8, 1.0, 1.3, 1.6, 2.0]
const DEFAULT_ZOOM: Record<RackDisplayMode, number> = {
  names: 0.6,
  images: 0.6,
  render: 1.35,
}

// The rack in 3D - three.js and all, in its own chunk.
const RackScene = lazyChunk(() => import("@/components/floorplan3d/rack-scene"))

const VIZ = ["2d", "3d"] as const
type Viz = (typeof VIZ)[number]

const SHOWS: readonly RackShow[] = ["all", "front", "rear"]
const SHOW_OPTIONS: readonly { value: RackShow; label: string }[] = [
  { value: "all", label: "All" },
  { value: "front", label: "Front-mounted" },
  { value: "rear", label: "Rear-mounted" },
]

function RackFaces({ rack, ports }: { rack: Rack; ports?: RackPortState }) {
  // The rack in 2D or in 3D, in the URL as the cabinet keeps its plate's.
  const [viz, setViz] = useUrlTab<Viz>("2d", "viz", VIZ)
  // The Way card's Show in rack: the cable whose way the 3D view lights.
  const search: Record<string, unknown> = useSearch({ strict: false })
  const wayCable = typeof search.cable === "string" ? search.cable : null
  const vizSwitch = (
    <SegmentedTabs<Viz>
      value={viz}
      onValueChange={setViz}
      items={[
        { value: "2d", label: "2D" },
        { value: "3d", label: "3D" },
      ]}
    />
  )
  const [mode, setMode] = useState<RackDisplayMode>("names")
  const [labels, setLabels] = useState(true)
  // Which gear to show, in the URL like the 2D | 3D switch; the live ports,
  // a choice this browser keeps (Ports, shared with the cabinet's plate).
  const [show, setShow] = useUrlTab<RackShow>("all", "show", SHOWS)
  const livePorts = useLivePortsShown()
  // The Pathways layer, a choice this browser keeps, and what its panel
  // shows.
  const pathwaysOn = useRackPathwaysShown()
  const waysFill = useCableWaysFill()
  // An existing one is in the URL, so its card in 3D can link to it.
  const [pathwayKey, setPathwayKey] = useUrlTab("", "pathway")
  const [preset, setPreset] = useState<PathwayTarget | null>(null)
  const pathway = useMemo<PathwayTarget | null>(
    () => preset ?? (pathwayKey ? { key: pathwayKey } : null),
    [preset, pathwayKey]
  )
  const setPathway = useCallback(
    (t: PathwayTarget | null) => {
      const key = t && "key" in t ? t.key : ""
      setPreset(t && !key ? t : null)
      if (key !== pathwayKey) setPathwayKey(key)
    },
    [pathwayKey, setPathwayKey]
  )
  const manager = useMemo(
    () => ({
      selected: pathwayKey || null,
      onOpen: (key: string) => setPathway({ key }),
    }),
    [pathwayKey, setPathway]
  )
  const layer = useMemo(
    () =>
      pathwaysOn
        ? {
            selected: pathway && "key" in pathway ? pathway.key : null,
            onOpen: setPathway,
          }
        : undefined,
    [pathwaysOn, pathway, setPathway]
  )
  // The panel narrows the faces: keep the pathway pressed (or the face
  // pressed to add one) in sight once the zoom has settled.
  useEffect(() => {
    if (!pathway) return
    const t = window.setTimeout(() => {
      const frame = frameRef.current
      const faces = facesRef.current
      const el =
        "key" in pathway
          ? faces?.querySelector(
              '[data-pathway][aria-pressed="true"], [data-manager][aria-pressed="true"]'
            )
          : pathway.preset.face
            ? faces?.querySelector(`[data-face="${pathway.preset.face}"]`)
            : null
      if (!frame || !el) return
      const f = frame.getBoundingClientRect()
      const r = el.getBoundingClientRect()
      if (r.right > f.right) frame.scrollLeft += r.right - f.right + 8
      else if (r.left < f.left) frame.scrollLeft -= f.left - r.left + 8
    }, 250)
    return () => window.clearTimeout(t)
  }, [pathway])
  const [zoom, setZoom] = useState(DEFAULT_ZOOM.names)
  const facesRef = useRef<HTMLDivElement>(null)
  const frameRef = useRef<HTMLDivElement>(null)
  // Until someone zooms by hand, the zoom steps down until front and rear
  // fit side by side in the frame, and starts over when the frame resizes.
  const [manual, setManual] = useState(false)
  const [frameWidth, setFrameWidth] = useState(0)
  useLayoutEffect(() => {
    const frame = frameRef.current
    if (!frame) return
    const ro = new ResizeObserver(() => setFrameWidth(frame.clientWidth))
    ro.observe(frame)
    return () => ro.disconnect()
  }, [viz])
  // The faces' own width: the Pathways layer's strips widen them once its
  // pathways load, and the zoom steps down for them too.
  const [facesWidth, setFacesWidth] = useState(0)
  useLayoutEffect(() => {
    const faces = facesRef.current
    if (!faces) return
    const ro = new ResizeObserver(() => setFacesWidth(faces.scrollWidth))
    ro.observe(faces)
    return () => ro.disconnect()
  }, [viz])
  const panelOpen = !!pathway
  // Front and rear one above the other: when even the smallest zoom can't
  // fit them side by side (the Pathways layer's strips, a narrow page, the
  // panel), rather than cutting the rear off.
  const [stacked, setStacked] = useState(false)
  useLayoutEffect(() => {
    setStacked(false)
    if (!manual) setZoom(DEFAULT_ZOOM[mode])
  }, [frameWidth, manual, mode, pathwaysOn, panelOpen])
  useLayoutEffect(() => {
    const frame = frameRef.current
    const faces = facesRef.current
    if (manual || !frame || !faces) return
    if (faces.scrollWidth > frame.clientWidth) {
      const smaller = [...ZOOM_STEPS].reverse().find((z) => z < zoom)
      if (smaller) setZoom(smaller)
      else if (!stacked) {
        setStacked(true)
        setZoom(DEFAULT_ZOOM[mode])
      }
    }
  }, [zoom, manual, frameWidth, facesWidth, stacked, mode])

  // Reset to the mode's sensible default zoom when switching modes.
  const changeMode = (m: RackDisplayMode) => {
    setMode(m)
    setManual(false)
    setZoom(DEFAULT_ZOOM[m])
  }
  const stepZoom = (dir: -1 | 1) => {
    setManual(true)
    const i = ZOOM_STEPS.findIndex((z) => z >= zoom)
    const cur = i < 0 ? ZOOM_STEPS.length - 1 : i
    const next = Math.min(ZOOM_STEPS.length - 1, Math.max(0, cur + dir))
    setZoom(ZOOM_STEPS[next])
  }

  return (
    <section className="min-w-0">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h2 className="text-[11px] font-semibold tracking-wide text-foreground uppercase">
          Elevation
        </h2>
      </div>
      <div className="rounded-lg border border-border bg-card p-4">
        {viz === "3d" ? (
          <Suspense
            fallback={
              <>
                <div className="mb-3 flex items-center">{vizSwitch}</div>
                <Loading className="h-[40rem] max-h-[80vh]" />
              </>
            }
          >
            <RackScene rackId={rack.id} lead={vizSwitch} cableId={wayCable} />
          </Suspense>
        ) : (
          <>
            <div
              data-part="elevation-toolbar"
              className="@container mb-3 flex items-center gap-3"
            >
              {vizSwitch}
              <SegmentedTabs<RackDisplayMode>
                value={mode}
                onValueChange={changeMode}
                items={[
                  { value: "names", label: "Names" },
                  { value: "images", label: "Images" },
                  { value: "render", label: "Render" },
                ]}
              />
              <DrawingDisplayMenu<RackShow>
                ticks={[
                  ...(mode !== "names"
                    ? [{ label: "Text", checked: labels, onChange: setLabels }]
                    : []),
                  {
                    label: "Ports",
                    checked: livePorts,
                    onChange: setLivePortsShown,
                  },
                  {
                    label: "Pathways",
                    checked: pathwaysOn,
                    onChange: (on) => {
                      setRackPathwaysShown(on)
                      if (!on) setPathway(null)
                    },
                  },
                  ...(pathwaysOn
                    ? [
                        {
                          label: "Fill",
                          checked: waysFill,
                          onChange: setCableWaysFill,
                        },
                      ]
                    : []),
                ]}
                choice={{
                  label: "Show",
                  value: show,
                  options: SHOW_OPTIONS,
                  onChange: setShow,
                }}
              />
              <div className="flex items-center gap-1">
                <BarIconButton
                  label="Zoom out"
                  disabled={zoom <= ZOOM_STEPS[0]}
                  onClick={() => stepZoom(-1)}
                >
                  <Minus />
                </BarIconButton>
                <BarIconButton
                  label="Zoom in"
                  disabled={zoom >= ZOOM_STEPS[ZOOM_STEPS.length - 1]}
                  onClick={() => stepZoom(1)}
                >
                  <Plus />
                </BarIconButton>
              </div>
              <RackExportMenu
                rack={rack}
                mode={mode}
                labels={labels}
                show={show}
                snapshot={facesRef}
                className="ml-auto"
              />
            </div>
            <div className="flex items-start gap-3">
              <HScroll
                viewportRef={frameRef}
                label="Rack faces"
                outerClassName="flex-1"
              >
                <div
                  ref={facesRef}
                  className={cn(
                    "mx-auto flex w-max items-start gap-8",
                    stacked && "flex-col"
                  )}
                >
                  {(["front", "rear"] as const).map((f) => (
                    <div key={f} data-face={f}>
                      <h3 className="mb-2 text-[10px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
                        {f}
                      </h3>
                      <RackElevation
                        rack={rack}
                        face={f}
                        mode={mode}
                        labels={labels}
                        showHeader={false}
                        scale={zoom}
                        draggable
                        ports={livePorts ? ports : undefined}
                        show={show}
                        pathways={layer}
                        manager={manager}
                      />
                    </div>
                  ))}
                </div>
              </HScroll>
              {pathway && (
                // The panel beside the faces, which shrink to fit beside it.
                <div className="relative min-h-[34rem] w-[20.75rem] shrink-0 self-stretch">
                  <PathwayPanel
                    rackId={rack.id}
                    target={pathway}
                    onClose={() => setPathway(null)}
                    onSelect={(key) => setPathway({ key })}
                  />
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  )
}
