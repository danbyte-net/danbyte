import { useEffect, useMemo, useRef, useState } from "react"
import type { ReactElement } from "react"
import { Link, useNavigate } from "@tanstack/react-router"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronRight,
  Plus,
  ZoomIn,
  ZoomOut,
} from "lucide-react"

import { api } from "@/lib/api"
import type {
  Prefix,
  PrefixRoleRef,
  SpaceMap as SpaceMapData,
  SpaceMapCell,
  SpaceMapLabel,
  SpaceMapRow,
  SpaceMapRun,
  SpaceMapSpan,
} from "@/lib/api"
import {
  bandGroups,
  bandLines,
  blockAt,
  cellActions,
  cellKind,
  cellNote,
  holdsBlock,
  insideNote,
  isDescendable,
  labelBands,
  runAt,
  supernetOf,
} from "@/lib/space-map"
import type {
  BandGroup,
  SpaceMapAction,
  SpaceMapCellKind,
} from "@/lib/space-map"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { cn, cssColor } from "@/lib/utils"
import { ColorBadge } from "@/components/cells/color-badge"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

interface SpaceMapProps {
  /** Parent prefix UUID - the map is fetched + IP/child create attach to it. */
  prefixId: string
  /** VRF UUID for the parent prefix - pre-fills the create page when the
   * user clicks a free cell. NULL = Global VRF. */
  vrfId?: string | null
  /** The prefix's own CIDR - the breadcrumb root. */
  rootCidr: string
  /** The zoom path, outermost first. The caller owns it - the prefix page
   * keeps it in the URL, so Back, a reload or a link lands on the same view. */
  zoom: string[]
  onZoomChange: (zoom: string[]) => void
  /** Offer "New prefix" / "Register an IP here" (RBAC). */
  canAddPrefix?: boolean
  canAddIp?: boolean
  /** Where the create forms return to after saving (this map, zoom kept). */
  returnTo?: string
  /** The view's own block when it isn't the prefix itself - zoomed out to a
   * block holding the page's prefix: the map is fetched within it. */
  rootWithin?: string
  /** Blocks on the trail before the root - the masters holding it,
   * outermost first; picking one zooms out to it. */
  lead?: TrailBlock[]
  /** Zoom out one bit from the root; absent when the root is as far out as
   * this map goes. */
  onZoomOut?: () => void
  /** Every size the map can zoom out to, outermost first (the ▾ menu). */
  levels?: (TrailBlock & { current: boolean; label?: string })[]
  /** The page's own prefix: outlined where the map shows it, and picking it
   * returns to it. */
  focus?: TrailBlock
}

/** A block on the zoom trail, and what picking it does. */
export interface TrailBlock {
  cidr: string
  onSelect: () => void
}

// Visual subnet map for a prefix (IPv4 or IPv6): a row per size, a chip per
// aligned subnet. One rule for every chip (cellKind in lib/space-map.ts):
//
//   green        → available: a prefix can be made here, in free space or in
//                  an empty part of a prefix.
//   filled       → a prefix, in its role's colour or grey.
//   empty, grey  → overlaps: smaller prefixes sit in it, shown faintly where
//                  they are, so it can't become a prefix itself.
//   faded + word → reserved, or unavailable (a prefix the reader may not view).
//
// A line along the top says whose space a chip is in: its role's colour, grey
// for a prefix without one. A chip with one
// action runs it on click; one with several opens a menu. The zoom path
// re-roots the map at a chip, which is also how it goes past the +8-bit row
// cap: a /18 draws down to /26, and zooming carries on from there.
export function SpaceMap({
  prefixId,
  vrfId = null,
  rootCidr,
  zoom,
  onZoomChange,
  canAddPrefix = true,
  canAddIp = true,
  returnTo,
  rootWithin,
  lead = [],
  onZoomOut,
  levels = [],
  focus,
}: SpaceMapProps) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const { values, setPref } = useUserPrefs()
  const layout: SpaceMapLayout =
    values.space_map_layout === "aligned" ? "aligned" : "grid"
  const v4Max = Number(values.space_map_v4_max ?? 31)
  const v6Max = Number(values.space_map_v6_max ?? 128)
  const current = zoom.at(-1)
  const within = current ?? rootWithin

  // After a zoom the clicked cell is gone; keep keyboard focus in the map.
  const rootRef = useRef<HTMLDivElement>(null)
  const holderRef = useRef<HTMLStyleElement>(null)
  const refocus = useRef(false)
  const zoomKey = zoom.join(",")
  useEffect(() => {
    if (!refocus.current) return
    refocus.current = false
    rootRef.current?.focus()
  }, [zoomKey])
  function zoomTo(next: string[]) {
    refocus.current = true
    onZoomChange(next)
  }

  // The map's width: in the aligned layout a cell shows its label only when
  // the whole label fits - a cut "10.0.112.0/2" reads as another network.
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const el = rootRef.current
    if (!el || typeof ResizeObserver === "undefined") return
    const ro = new ResizeObserver(([entry]) =>
      setWidth(entry.contentRect.width)
    )
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // Rows past the +8 window asked for with "Show /25", for this view only.
  const viewKey = `${prefixId}|${within ?? ""}`
  const [deep, setDeep] = useState({ at: "", n: 0 })
  const deeper = deep.at === viewKey ? deep.n : 0
  const space = useQuery({
    queryKey: [
      "prefix-space-map",
      prefixId,
      within ?? "",
      v4Max,
      v6Max,
      deeper,
    ],
    queryFn: () => {
      const p = new URLSearchParams({
        v4_max: String(v4Max),
        v6_max: String(v6Max),
        details: "0",
      })
      if (within) p.set("within", within)
      if (deeper) p.set("deeper", String(deeper))
      return api<SpaceMapData>(
        `/api/prefixes/${prefixId}/space-map/?${p.toString()}`
      )
    },
    // Keep the rows on screen while the next one loads.
    placeholderData: (prev) =>
      prev && prev.root === (within ?? rootCidr) ? prev : undefined,
  })
  const data = space.data
  // The most specific prefix holding the view: free blocks belong to it.
  const context = data?.context ?? null
  const marks: Marks = useMemo(
    () => ({
      roles: data?.roles ?? {},
      labels: data?.labels ?? {},
      plain: data?.plain ?? [],
    }),
    [data]
  )
  /** The new-prefix form, with the site and role of the prefix the block is
   * in. `roleId`: the role the map shows there, from further out if need be. */
  async function gotoCreatePrefix(
    cidr: string,
    holderId: string,
    roleId: string | null | undefined
  ) {
    const holder = await qc
      .fetchQuery({
        queryKey: ["prefix", holderId],
        queryFn: () => api<Prefix>(`/api/prefixes/${holderId}/`),
        staleTime: 30_000,
      })
      .catch(() => null)
    const role = roleId ?? holder?.role?.id
    nav({
      to: "/prefixes/new",
      search: {
        cidr,
        vrf: vrfId ?? undefined,
        site: holder?.site?.id,
        location: undefined,
        ...(role ? { role } : {}),
        ...(returnTo ? { from: returnTo } : {}),
      },
    })
  }
  function gotoCreateIp(cidr: string, holderId?: string | false | null) {
    nav({
      to: "/ips/new",
      search: {
        address: firstHost(cidr),
        prefix: holderId || (context?.id ?? prefixId),
        ...(returnTo ? { from: returnTo } : {}),
      },
    })
  }

  // Outline the prefix that holds the chip under the pointer or in focus. By
  // a style rule, not state: a map has some 500 chips.
  function showHolder(target: EventTarget | null) {
    const id =
      target instanceof Element
        ? target.closest<HTMLElement>("[data-holder]")?.dataset.holder
        : undefined
    if (holderRef.current)
      holderRef.current.textContent = id
        ? `[data-prefix=${JSON.stringify(id)}]{outline:2px solid var(--foreground);outline-offset:1px;z-index:1}`
        : ""
  }

  let body: ReactElement | null = null
  if (space.isLoading) body = <Loading />
  else if (space.isError) body = <QueryError error={space.error} />
  else if (data && !data.supported)
    body = (
      <EmptyState title="Nothing to subdivide">
        A map needs IPv4 /30 or shorter, IPv6 /127 or shorter.
      </EmptyState>
    )
  else if (data && data.rows.length === 0)
    body = <EmptyState title="No aligned subnets to show" />
  else if (data)
    body = (
      <>
        {layout === "aligned" && (
          <LabelBands
            root={data.root ?? current ?? rootCidr}
            marks={marks}
            width={width}
            expanded={values.space_map_names === true}
            onExpand={(on) => setPref("space_map_names", on)}
            onZoom={(cidr) => zoomTo([...zoom, cidr])}
          />
        )}
        {data.rows.map((row) =>
          row.runs ? (
            <RunRow
              key={row.prefixlen}
              row={row}
              runs={row.runs}
              marks={marks}
              root={data.root ?? current ?? rootCidr}
              onZoom={(cidr) => zoomTo([...zoom, cidr])}
            />
          ) : (
            <section key={row.prefixlen}>
              <RowHeading row={row} />
              <div
                className={cn(
                  "grid",
                  layout === "aligned" ? "gap-px" : "gap-1"
                )}
                style={{
                  gridTemplateColumns: `repeat(${rowColumns(layout, row.count)}, minmax(0, 1fr))`,
                }}
              >
                {row.cells.map((cell, i) => (
                  <Cell
                    key={cell.cidr}
                    cell={cell}
                    marks={marks}
                    title={
                      layout === "grid" && rowColumns(layout, row.count) === 8
                        ? cellTitle(cell, marks)
                        : null
                    }
                    name={cellName(
                      cell,
                      row.cells[i - 1],
                      marks,
                      layout,
                      width,
                      rowColumns(layout, row.count)
                    )}
                    fit={cellFit(
                      layout,
                      row.count,
                      width,
                      labelChars(row.cells)
                    )}
                    actions={cellActions(cell, {
                      allowPrefix: canAddPrefix,
                      allowIp: canAddIp,
                    })}
                    onZoom={() => zoomTo([...zoom, cell.cidr])}
                    focused={
                      !focus
                        ? false
                        : focus.cidr === cell.cidr
                          ? "self"
                          : holdsBlock(cell.cidr, focus.cidr)
                            ? "holder"
                            : false
                    }
                    onFocusSelect={
                      focus?.cidr === cell.cidr ? focus.onSelect : undefined
                    }
                    onCreatePrefix={() =>
                      void gotoCreatePrefix(
                        cell.cidr,
                        (cell.room && cell.prefix_id) ||
                          (context?.id ?? prefixId),
                        cell.role ?? context?.role?.id
                      )
                    }
                    onCreateIp={() =>
                      gotoCreateIp(cell.cidr, cell.room && cell.prefix_id)
                    }
                  />
                ))}
              </div>
            </section>
          )
        )}
        {data.more && (
          <div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={space.isFetching}
              onClick={() => setDeep({ at: viewKey, n: deeper + 1 })}
            >
              {space.isFetching && space.isPlaceholderData
                ? "Loading…"
                : `Show /${data.more.prefixlen} (${data.more.count.toLocaleString()})`}
            </Button>
          </div>
        )}
      </>
    )

  return (
    <div
      ref={rootRef}
      tabIndex={-1}
      role="region"
      aria-label={`Space map of ${current ?? rootCidr}`}
      className="flex flex-col gap-6 outline-none"
      onPointerOver={(e) => showHolder(e.target)}
      onPointerLeave={() => showHolder(null)}
      onFocus={(e) => showHolder(e.target)}
      onBlur={() => showHolder(null)}
    >
      <style ref={holderRef} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-4">
          <SegmentedTabs
            items={LAYOUTS}
            value={layout}
            onValueChange={(v) => setPref("space_map_layout", v)}
          />
          <Legend data={data} />
          <RolePills roles={shownRoles(marks, data)} />
        </div>
        {(zoom.length > 0 || lead.length > 0 || levels.length > 1) && (
          <ZoomTrail
            root={rootCidr}
            steps={zoom}
            holder={context}
            lead={lead}
            levels={levels}
            onZoomOut={onZoomOut}
            onJump={(depth) => zoomTo(zoom.slice(0, depth))}
          />
        )}
      </div>
      {body}
    </div>
  )
}

/** A row's count, and what else sits in its available chips. On a deep row,
 * also the subnet under the pointer. */
function RowHeading({
  row,
  extra,
}: {
  row: SpaceMapRow
  extra?: ReactElement | null
}) {
  const available = row.available_count ?? row.free_count
  return (
    <h3 className="mb-2 text-xs font-medium">
      <span className="font-mono">/{row.prefixlen}</span>{" "}
      <span className="num ml-1 font-normal text-muted-foreground">
        {available.toLocaleString()} of {row.count.toLocaleString()} available
        {row.dirty_count > 0 && ` · ${row.dirty_count} with stray IPs`}
        {row.ranged_count > 0 && ` · ${row.ranged_count} with an IP range`}
      </span>
      {extra}
    </h3>
  )
}

/**
 * A row past the +8 window - up to 65,536 subnets - as one strip: the
 * prefixes, stray IPs and IP ranges drawn where they sit, the rest the green
 * of available space. Point at it (or move with the
 * arrow keys) for the subnet there; a click or Enter zooms in so that
 * subnet becomes a cell of its own.
 */
function RunRow({
  row,
  runs,
  marks,
  root,
  onZoom,
}: {
  row: SpaceMapRow
  runs: SpaceMapRun[]
  marks: Marks
  root: string
  onZoom: (cidr: string) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [at, setAt] = useState<number | null>(null)
  const pct = (n: number) => `${(n / row.count) * 100}%`
  const indexAt = (x: number) => {
    const box = ref.current?.getBoundingClientRect()
    if (!box || box.width <= 0) return 0
    const i = Math.floor(((x - box.left) / box.width) * row.count)
    return Math.min(row.count - 1, Math.max(0, i))
  }
  const rootLen = Number(root.split("/")[1])
  const zoomTo = (i: number) => {
    const cell = blockAt(root, row.prefixlen, i)
    const target = supernetOf(cell, Math.max(rootLen + 1, row.prefixlen - 8))
    if (target) onZoom(target)
  }
  const run = at === null ? null : runAt(runs, at)
  const roleRuns = row.role_runs ?? []
  const under = at === null ? null : runAt(roleRuns, at)
  const role = under ? marks.roles[under[2]] : undefined
  const filled = row.filled ?? []
  const taker = at === null ? null : runAt(filled, at)
  const step = Math.max(1, Math.round(row.count / 64))
  return (
    <section>
      <RowHeading
        row={row}
        extra={
          at === null ? null : (
            <span className="ml-2 font-normal text-muted-foreground">
              ·{" "}
              <span className="font-mono text-foreground">
                {blockAt(root, row.prefixlen, at)}
              </span>{" "}
              {taker
                ? taker[3]
                  ? CLOSED[taker[3]].toLowerCase()
                  : taker[4]
                    ? "a prefix"
                    : "overlaps a prefix"
                : "available"}
              {run?.[3] ? ", stray IPs" : ""}
              {run?.[4] ? ", IP range" : ""}
              {role && <span className="text-foreground"> · {role.name}</span>}
            </span>
          )
        }
      />
      <div
        ref={ref}
        tabIndex={0}
        role="group"
        aria-label={`/${row.prefixlen} subnets: point or use the arrow keys, Enter zooms in`}
        className={cn(
          "relative h-7 cursor-pointer overflow-hidden rounded-md ring-1 ring-emerald-200 outline-none ring-inset focus-visible:ring-2 focus-visible:ring-ring dark:ring-emerald-900",
          FREE_FILL
        )}
        onMouseMove={(e) => setAt(indexAt(e.clientX))}
        onMouseLeave={() => setAt(null)}
        onBlur={() => setAt(null)}
        onClick={(e) => zoomTo(indexAt(e.clientX))}
        onKeyDown={(e) => {
          const i = at ?? 0
          const by = e.shiftKey ? step : 1
          if (e.key === "ArrowRight") setAt(Math.min(row.count - 1, i + by))
          else if (e.key === "ArrowLeft") setAt(Math.max(0, i - by))
          else if (e.key === "Home") setAt(0)
          else if (e.key === "End") setAt(row.count - 1)
          else if (e.key === "Enter" || e.key === " ") zoomTo(i)
          else return
          e.preventDefault()
        }}
      >
        {filled.map((f) => (
          <span
            key={`f${f[0]}`}
            aria-hidden
            data-slot="run"
            className="pointer-events-none absolute inset-y-0"
            style={{
              left: pct(f[0]),
              width: pct(f[1] - f[0] + 1),
              minWidth: 1,
              background: f[3]
                ? "color-mix(in oklab, var(--muted) 35%, var(--background))"
                : "var(--background)",
            }}
          >
            {!f[3] && (
              <span
                className="absolute inset-0"
                style={{
                  background: prefixFill(f[2] ? marks.roles[f[2]] : undefined),
                  opacity: f[4] ? 1 : 0.5,
                }}
              />
            )}
          </span>
        ))}
        {roleRuns.map((r) =>
          r[2] in marks.roles ? (
            <RoleLine
              key={`l${r[0]}`}
              role={marks.roles[r[2]]}
              style={{
                left: pct(r[0]),
                right: "auto",
                width: pct(r[1] - r[0] + 1),
                minWidth: 1,
              }}
            />
          ) : null
        )}
        {runs.map((r) =>
          r[3] || r[4] ? (
            <span
              key={r[0]}
              aria-hidden
              data-slot="run-mark"
              className={r[4] ? RANGE_STRIP : STRAY_STRIP}
              style={{
                left: pct(r[0]),
                width: pct(r[1] - r[0] + 1),
                minWidth: 2,
              }}
            />
          ) : null
        )}
        {at !== null && (
          <span
            aria-hidden
            className="pointer-events-none absolute inset-y-0 ring-2 ring-primary ring-inset"
            style={{ left: pct(at), width: pct(1), minWidth: 3 }}
          />
        )}
      </div>
    </section>
  )
}

// Zoom out one level, or jump to any block on the path. The last crumb is the
// block on screen; when that block is (or sits in) a child prefix, the prefix
// is one click away.
function ZoomTrail({
  root,
  steps,
  holder,
  lead,
  levels,
  onZoomOut,
  onJump,
}: {
  root: string
  steps: string[]
  holder: SpaceMapData["context"]
  lead: TrailBlock[]
  levels: (TrailBlock & { current: boolean; label?: string })[]
  onZoomOut?: () => void
  onJump: (depth: number) => void
}) {
  const trail = [root, ...steps]
  const here = steps.at(-1)
  // Out of a zoom first, then - on a prefix inside a master - out of the
  // prefix itself, one bit at a time.
  const canOut = steps.length > 0 || !!onZoomOut
  return (
    <div className="flex flex-wrap items-center gap-1 text-[11px] text-muted-foreground">
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label="Zoom out"
            disabled={!canOut}
            onClick={() =>
              steps.length > 0 ? onJump(steps.length - 1) : onZoomOut?.()
            }
          >
            <ZoomOut />
          </Button>
        </TooltipTrigger>
        <TooltipContent>Zoom out</TooltipContent>
      </Tooltip>
      {levels.length > 1 && (
        <DropdownMenu>
          <Tooltip>
            <TooltipTrigger asChild>
              <DropdownMenuTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  aria-label="Zoom to a size"
                >
                  <ChevronDown />
                </Button>
              </DropdownMenuTrigger>
            </TooltipTrigger>
            <TooltipContent>Zoom to a size</TooltipContent>
          </Tooltip>
          <DropdownMenuContent
            align="start"
            className="max-h-(--radix-dropdown-menu-content-available-height) w-max overflow-y-auto"
          >
            {levels.map((l) => (
              <DropdownMenuItem key={l.cidr} onSelect={l.onSelect}>
                <Check
                  className={cn("h-3.5 w-3.5", !l.current && "invisible")}
                />
                <span className="font-mono text-xs">{l.cidr}</span>
                {l.label && (
                  <span className="text-xs text-muted-foreground">
                    {l.label}
                  </span>
                )}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {lead.map((b) => (
        <span key={b.cidr} className="contents">
          <button
            type="button"
            onClick={b.onSelect}
            className="link font-mono hover:text-foreground"
          >
            {b.cidr}
          </button>
          <ChevronRight className="h-3 w-3 opacity-60" />
        </span>
      ))}
      {trail.map((cidr, i) => (
        <span key={i} className="contents">
          {i > 0 && <ChevronRight className="h-3 w-3 opacity-60" />}
          {i < trail.length - 1 ? (
            <button
              type="button"
              onClick={() => onJump(i)}
              className="link font-mono hover:text-foreground"
            >
              {cidr}
            </button>
          ) : holder && holder.cidr === cidr ? (
            <Link
              to="/prefixes/$id"
              params={{ id: holder.id }}
              className="link font-mono font-medium text-foreground"
            >
              {cidr}
            </Link>
          ) : (
            <span className="font-mono font-medium text-foreground">
              {cidr}
            </span>
          )}
        </span>
      ))}
      {holder && holder.cidr !== here && (
        <span className="ml-1.5">
          in{" "}
          <Link
            to="/prefixes/$id"
            params={{ id: holder.id }}
            className="link font-mono hover:text-foreground"
          >
            {holder.cidr}
          </Link>
        </span>
      )}
      {holder?.role && (
        <ColorBadge
          name={holder.role.name}
          color={holder.role.color || undefined}
          className="ml-1"
        />
      )}
    </div>
  )
}

// Best-effort first-host extraction for a CIDR string. Splits on "/" and
// returns the network address - the IP form will validate.
function firstHost(cidr: string): string {
  const slash = cidr.indexOf("/")
  return slash > 0 ? cidr.slice(0, slash) : cidr
}

type SpaceMapLayout = "grid" | "aligned"

const LAYOUTS = [
  { value: "grid", label: "Grid" },
  { value: "aligned", label: "Aligned" },
] as const

// Grid: up to 8 cells a line, every cell labelled. Aligned: a row's cells on
// one line, so each sits under the block it splits; one gap for every row
// keeps the edges lined up.
function rowColumns(layout: SpaceMapLayout, count: number) {
  if (layout === "aligned") return count
  return count <= 2 ? 2 : count <= 4 ? 4 : 8
}

/** How much a cell has room for: its label, a smaller label, or only its
 * colour (the tooltip names it). */
type CellFit = "label" | "small" | "bare"

function cellFit(
  layout: SpaceMapLayout,
  count: number,
  width: number,
  chars: number
): CellFit {
  if (layout === "grid") return "label"
  if (!width) return count <= 8 ? "label" : "bare"
  // One 1px gap between cells; a mono digit is about 0.62em wide.
  const cell = (width - (count - 1)) / count
  if (cell >= chars * 11 * 0.62 + 16) return "label"
  if (cell >= chars * 10 * 0.62 + 4) return "small"
  return "bare"
}

/** The longest label in a row, in characters. */
const labelChars = (cells: readonly { cidr: string }[]) =>
  Math.max(0, ...cells.map((c) => c.cidr.length))

const CELL_BASE =
  "relative block w-full overflow-hidden ring-1 ring-inset transition outline-none focus-visible:ring-2 focus-visible:ring-ring"
const CELL = `${CELL_BASE} rounded-md px-2 py-1.5 text-center font-mono text-[11px] font-medium`
const CELL_FIT: Record<CellFit, string> = {
  label: CELL,
  small: `${CELL_BASE} rounded-[4px] px-0.5 py-1.5 text-center font-mono text-[10px] font-medium whitespace-nowrap`,
  bare: `${CELL_BASE} h-7 min-w-0 rounded-[2px]`,
}

// A prefix without a role, and what a planner strip shows as taken.
export const USED_FILL =
  "bg-[color-mix(in_oklab,var(--foreground)_20%,var(--background))]"
export const FREE_FILL = "bg-emerald-100 dark:bg-emerald-950/40"

/** A prefix's fill: its role's colour, quiet enough to read on, or grey. */
const prefixFill = (role?: PrefixRoleRef) =>
  role
    ? `color-mix(in oklab, ${cssColor(role.color) ?? "var(--foreground)"} 38%, var(--background))`
    : "color-mix(in oklab, var(--foreground) 24%, var(--background))"

/** Space no prefix can go in, in words. */
const CLOSED = {
  reserved: "Reserved",
  used: "In use",
  hidden: "Unavailable",
} as const

/** A role's line along the top edge of what it labels. */
function RoleLine({
  role,
  style,
}: {
  role?: PrefixRoleRef
  style?: React.CSSProperties
}) {
  return (
    <span
      aria-hidden
      data-slot="role-line"
      className={cn(
        "pointer-events-none absolute inset-x-0 top-0 h-0.5",
        !role?.color && "bg-foreground/45"
      )}
      style={{ backgroundColor: cssColor(role?.color ?? ""), ...style }}
    />
  )
}

const GREEN = `${FREE_FILL} ring-emerald-200 hover:bg-emerald-200 hover:ring-emerald-400 dark:ring-emerald-900 dark:hover:bg-emerald-900/50 dark:hover:ring-emerald-700`
const FADED = "bg-muted/35 text-muted-foreground ring-border"

const TONE: Record<SpaceMapCellKind, string> = {
  available: `${GREEN} text-emerald-700 dark:text-emerald-300`,
  overlaps:
    "bg-background text-muted-foreground/80 ring-border hover:ring-foreground/40",
  prefix: "text-foreground ring-transparent hover:brightness-110 font-semibold",
  reserved: `${FADED} hover:ring-foreground/40`,
  used: `${FADED} hover:ring-foreground/40`,
  unavailable: FADED,
}

// An IP range: a strip along the bottom edge, where the range sits.
const RANGE_STRIP =
  "pointer-events-none absolute bottom-0 h-[3px] bg-amber-500/80 dark:bg-amber-400/70"
// Stray IPs on a deep row, where a chip would show their number.
const STRAY_STRIP =
  "pointer-events-none absolute bottom-0 h-[3px] bg-emerald-600 dark:bg-emerald-400"

// Where a span sits in its cell. Anchored to the nearer edge, so the 3px
// floor grows inward and a sliver at the end of the block isn't clipped.
function spanStyle([start, end]: SpaceMapSpan) {
  return {
    ...(start < 1 - end
      ? { left: `${start * 100}%` }
      : { right: `${(1 - end) * 100}%` }),
    width: `${(end - start) * 100}%`,
    minWidth: 3,
  }
}

function CellFace({
  cell,
  kind,
  fit,
  marks,
  name,
  title,
}: {
  cell: SpaceMapCell
  kind: SpaceMapCellKind
  fit: CellFit
  marks: Marks
  name: string | null
  title: string | null
}) {
  const role = cell.role ? marks.roles[cell.role] : undefined
  const roleSpans = (cell.role_spans ?? []).filter((s) => s[2] in marks.roles)
  // The smaller prefixes in the chip: grey, their role's colour over it.
  const spans =
    kind !== "available" && kind !== "unavailable" && kind !== "used"
      ? cell.state === "partial"
        ? cell.used_spans
        : (cell.inner_spans ?? [])
      : []
  const own = cell.exact && cell.label === cell.prefix_id
  // What sits in a chip is a shadow there: the prefix itself is on its own row.
  const faint = kind === "prefix" ? 1 : 0.5
  return (
    <>
      {kind === "prefix" && (
        <span
          aria-hidden
          data-slot="prefix-fill"
          className="pointer-events-none absolute inset-0"
          style={{ background: prefixFill(own ? role : undefined) }}
        />
      )}
      {spans.map((span, i) => (
        <span
          key={i}
          aria-hidden
          data-slot="used-span"
          className="pointer-events-none absolute inset-y-0"
          style={{
            ...spanStyle(span),
            background: prefixFill(),
            opacity: faint * (span[2] < 1 ? 0.6 : 1),
          }}
        />
      ))}
      {roleSpans.map(([a, b, id], i) => (
        <span
          key={`t${i}`}
          aria-hidden
          data-slot="role-span"
          className="pointer-events-none absolute inset-y-0"
          style={{
            ...spanStyle([a, b, 1]),
            background: prefixFill(marks.roles[id]),
            opacity: faint,
          }}
        />
      ))}
      {kind === "prefix" && (
        <span
          aria-hidden
          data-slot="prefix-edge"
          className={cn(
            "pointer-events-none absolute inset-0 rounded-[inherit] ring-1 ring-inset",
            fit === "bare" ? "ring-foreground/45" : "ring-foreground/60"
          )}
        />
      )}
      {(role ||
        (cell.state === "full" &&
          (!cell.closed || cell.closed === "used"))) && (
        <RoleLine role={role} />
      )}
      {roleSpans.map(([a, b, id], i) => (
        <RoleLine
          key={`r${i}`}
          role={marks.roles[id]}
          style={{
            ...spanStyle([a, b, 1]),
            [a < 1 - b ? "right" : "left"]: "auto",
          }}
        />
      ))}
      {cell.state !== "full" &&
        cell.range_spans.map((span, i) => (
          <span
            key={`r${i}`}
            aria-hidden
            data-slot="range-span"
            className={RANGE_STRIP}
            style={spanStyle(span)}
          />
        ))}
      {fit !== "bare" &&
        (title ? (
          <span className="relative block leading-4">
            <span className="block truncate font-sans text-xs text-foreground">
              {title}
            </span>
            <span className="block font-normal text-foreground/75">
              {cell.cidr}
            </span>
          </span>
        ) : (
          <span className="relative">
            {name && (
              <span className="mr-1.5 font-sans text-foreground">{name}</span>
            )}
            {cell.cidr}
          </span>
        ))}
      {cell.dirty && fit !== "bare" && (
        <span className="num absolute top-[2px] right-[3px] inline-flex h-[10px] min-w-[10px] items-center justify-center px-[2px] text-[8px] leading-none font-semibold text-emerald-700/70 dark:text-emerald-300/70">
          {cell.ip_count}
        </span>
      )}
    </>
  )
}

/** One tooltip at a time: a fading one would still be up when the pointer is
 * three chips on. */
const NO_FADE = "animate-none!"

function Cell({
  cell,
  fit,
  marks,
  name,
  title,
  actions,
  onZoom,
  focused = false,
  onFocusSelect,
  onCreatePrefix,
  onCreateIp,
}: {
  cell: SpaceMapCell
  fit: CellFit
  marks: Marks
  /** Shown before the CIDR: what the prefix is, or whose space this is. */
  name: string | null
  /** A prefix's name on a line of its own, over the CIDR. */
  title: string | null
  actions: SpaceMapAction[]
  onZoom: () => void
  /** The page's own prefix ("self": outlined, and "Open" returns to it), or
   * a block holding it ("holder": a dashed outline to follow down). */
  focused?: "self" | "holder" | false
  onFocusSelect?: () => void
  onCreatePrefix: () => void
  onCreateIp: () => void
}) {
  const under = cell.label ? marks.labels[cell.label] : undefined
  const role = cell.role ? marks.roles[cell.role] : undefined
  const inside = (cell.role_spans ?? []).flatMap(([, , id]) =>
    id in marks.roles ? [marks.roles[id]] : []
  )
  const kind = cellKind(cell)
  const note = cellNote(cell, under)
  const about = under?.description || cell.name
  const label = [cell.cidr, role?.name, about, note].filter(Boolean).join(", ")
  const cls = cn(
    CELL_FIT[fit],
    "cursor-pointer",
    TONE[kind],
    focused === "self" &&
      "outline-2 outline-offset-2 outline-primary outline-solid",
    focused === "holder" &&
      "outline-1 outline-offset-1 outline-primary/70 outline-dashed"
  )
  // What the pointer outlines: the prefix this chip is, or sits in.
  const data = {
    "data-kind": kind,
    "data-holder": cell.state === "full" ? cell.prefix_id : undefined,
    "data-prefix": cell.exact ? cell.prefix_id : undefined,
  }
  const face = (
    <CellFace
      cell={cell}
      kind={kind}
      fit={fit}
      marks={marks}
      name={name}
      title={title}
    />
  )
  const run = (action: SpaceMapAction) => {
    if (action.kind === "zoom") onZoom()
    else if (action.kind === "new-prefix") onCreatePrefix()
    else if (action.kind === "new-ip") onCreateIp()
  }
  const tip = (trigger: ReactElement) => (
    <Tooltip disableHoverableContent>
      <TooltipTrigger asChild>{trigger}</TooltipTrigger>
      {role || inside.length || about ? (
        <TooltipContent
          variant="panel"
          className={cn(
            NO_FADE,
            "max-w-none flex-col items-start gap-1 whitespace-nowrap"
          )}
        >
          <span className="flex items-center gap-2">
            <span className="font-mono font-medium">{cell.cidr}</span>
            {role && <RolePills roles={[role]} />}
          </span>
          {about && <span className="max-w-72 truncate">{about}</span>}
          <span className="text-muted-foreground">{note}</span>
          {inside.length > 0 && (
            <span className="flex items-center gap-1.5 text-muted-foreground">
              Holds
              <RolePills roles={inside} />
            </span>
          )}
        </TooltipContent>
      ) : (
        <TooltipContent
          className={cn(
            NO_FADE,
            "max-w-none flex-col items-start gap-0.5 whitespace-nowrap"
          )}
        >
          <span className="font-mono font-medium">{cell.cidr}</span>
          <span>{note}</span>
        </TooltipContent>
      )}
    </Tooltip>
  )

  if (actions.length === 0) {
    return tip(
      <span
        tabIndex={0}
        aria-label={label}
        {...data}
        className={cn(cls, "cursor-default")}
      >
        {face}
      </span>
    )
  }

  if (actions.length === 1) {
    const [only] = actions
    if (only.kind === "open" && onFocusSelect) {
      return tip(
        <button
          type="button"
          aria-label={label}
          {...data}
          className={cls}

          onClick={onFocusSelect}
        >
          {face}
        </button>
      )
    }
    if (only.kind === "open") {
      return tip(
        <Link
          to="/prefixes/$id"
          params={{ id: only.prefix.id }}
          aria-label={label}
          {...data}
          className={cls}
        >
          {face}
        </Link>
      )
    }
    return tip(
      <button
        type="button"
        aria-label={label}
        {...data}
        className={cls}

        onClick={() => run(only)}
      >
        {face}
      </button>
    )
  }

  return (
    <DropdownMenu>
      {tip(
        <DropdownMenuTrigger asChild>
          <button type="button" aria-label={label} {...data} className={cls}>
            {face}
          </button>
        </DropdownMenuTrigger>
      )}
      <DropdownMenuContent align="start" className="w-max min-w-56">
        {actions.map((action) =>
          action.kind === "open" && onFocusSelect ? (
            <DropdownMenuItem key="open" onSelect={onFocusSelect}>
              <ArrowUpRight className="h-3.5 w-3.5" />
              <MenuLabel verb="Back to" cidr={action.prefix.cidr} />
            </DropdownMenuItem>
          ) : action.kind === "open" ? (
            <DropdownMenuItem key="open" asChild>
              <Link to="/prefixes/$id" params={{ id: action.prefix.id }}>
                <ArrowUpRight className="h-3.5 w-3.5" />
                <MenuLabel verb="Open" cidr={action.prefix.cidr} />
              </Link>
            </DropdownMenuItem>
          ) : (
            <DropdownMenuItem key={action.kind} onSelect={() => run(action)}>
              {action.kind === "zoom" ? (
                <>
                  <ZoomIn className="h-3.5 w-3.5" />
                  <MenuLabel verb="Zoom into" cidr={action.cidr} />
                </>
              ) : action.kind === "new-prefix" ? (
                <>
                  <Plus className="h-3.5 w-3.5" />
                  <MenuLabel verb="New prefix" cidr={action.cidr} />
                </>
              ) : (
                <>
                  <Plus className="h-3.5 w-3.5" /> Register an IP here
                </>
              )}
            </DropdownMenuItem>
          )
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

// One line, however long the CIDR (an IPv6 one is).
function MenuLabel({ verb, cidr }: { verb: string; cidr: string }) {
  return (
    <span className="whitespace-nowrap">
      {verb} <span className="font-mono text-xs">{cidr}</span>
    </span>
  )
}

/** What a map labels with: its roles, and the largest labelled prefixes. */
interface Marks {
  roles: Readonly<Record<string, PrefixRoleRef>>
  labels: Readonly<Record<string, SpaceMapLabel>>
  /** Prefixes without a role, when all can be named. */
  plain: NonNullable<SpaceMapData["plain"]>
}

/** The roles on screen, the bands' first. */
function shownRoles({ roles, labels }: Marks, data?: SpaceMapData) {
  const ids = new Set(Object.values(labels).map((l) => l.role))
  for (const row of data?.rows ?? []) {
    for (const c of row.cells) if (c.role) ids.add(c.role)
    for (const r of row.role_runs ?? []) ids.add(r[2])
  }
  return [...ids].flatMap((id) => (id in roles ? [roles[id]] : []))
}

/** What a chip is called before its CIDR, where that fits: a prefix by its role
 * or description. An empty part names its role once, on the first chip of a
 * grid row's block - aligned, the labels above the rows do. */
function cellName(
  cell: SpaceMapCell,
  before: SpaceMapCell | undefined,
  { roles }: Marks,
  layout: SpaceMapLayout,
  width: number,
  columns: number
): string | null {
  const own = cell.exact && cell.label === cell.prefix_id
  const role =
    cell.role && cell.role in roles ? roles[cell.role].name : undefined
  // In use is said by the chip above it; every one would repeat it.
  const name =
    cell.closed && cell.closed !== "used"
      ? [cell.exact ? (own ? role : cell.name) : null, CLOSED[cell.closed]]
          .filter(Boolean)
          .join(" · ")
      : cell.exact
        ? own
          ? role
          : cell.name
        : layout === "grid" && cell.label !== before?.label
          ? role
          : undefined
  if (!name || !width) return null
  const room = (width - (columns - 1) * 4) / columns - cell.cidr.length * 6.8
  return room >= name.length * 7 + 34 ? name : null
}

/** What a prefix's own chip says over its CIDR in the narrow grid chips: its
 * role and description, cut where the chip ends - the tooltip has it whole. */
function cellTitle(
  cell: SpaceMapCell,
  { roles, labels }: Marks
): string | null {
  if (!cell.exact) return null
  const own = !!cell.label && cell.label === cell.prefix_id
  const parts = own
    ? [
        cell.role && cell.role in roles ? roles[cell.role].name : "",
        cell.label && cell.label in labels
          ? labels[cell.label].description
          : "",
      ]
    : [cell.name]
  if (cell.closed) parts.unshift(CLOSED[cell.closed])
  return parts.filter(Boolean).join(" · ") || null
}

/** Role pills, each role once. */
function RolePills({ roles: all }: { roles: readonly PrefixRoleRef[] }) {
  const roles = new Map(all.map((r) => [r.id, r]))
  if (!roles.size) return null
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      {[...roles.values()].map((r) => (
        <ColorBadge key={r.id} name={r.name} color={r.color || undefined} />
      ))}
    </span>
  )
}

const LABEL_H = 42
/** Up to this many, every prefix is named above the rows. */
const MAX_NAMED = 24
/** Lines of names past that. */
const MAX_LINES = 3
/** Prefixes a group's menu lists; the rest are in the rows. */
const MAX_LISTED = 12

/**
 * The prefixes over the aligned rows: a line in the role's colour, grey without
 * one, across the block each is, with its name under it. Only the main roles,
 * until expanded: then all of them while there are few, one inside another on
 * a line below, and past that the outermost, small neighbours of one role under one name - the rows show the
 * rest. A name always shows whole; one that would run into the next goes a
 * line down.
 */
function LabelBands({
  root,
  marks,
  width,
  expanded,
  onExpand,
  onZoom,
}: {
  root: string
  marks: Marks
  width: number
  /** Name the smaller prefixes and those without a role too. */
  expanded: boolean
  onExpand: (on: boolean) => void
  onZoom: (cidr: string) => void
}) {
  const { labels, roles, plain } = marks
  const all: Record<
    string,
    { cidr: string; name: string; description: string; role?: PrefixRoleRef }
  > = {}
  for (const [id, l] of Object.entries(labels))
    all[id] = {
      cidr: l.cidr,
      name: roles[l.role].name,
      description: l.description,
      role: roles[l.role],
    }
  for (const p of plain)
    all[p.id] = { cidr: p.cidr, name: p.description || p.cidr, description: "" }

  const every = labelBands(root, all)
  if (!every.length || !width) return null
  // The main roles: those in no other prefix with a role.
  const bands = expanded
    ? every
    : labelBands(root, labels).filter((b) => b.depth === 0)
  const textWidth = (name: string, description: string, cidr = "") =>
    Math.min(
      320,
      16 +
        Math.max((name.length + description.length + 1) * 7, cidr.length * 6.8)
    )
  const need = (id: string) =>
    textWidth(all[id].name, all[id].description, all[id].cidr)
  const few = expanded && bands.length <= MAX_NAMED
  const groups: BandGroup[] = few
    ? bands.map((b) => ({ ...b, members: [b] }))
    : bandGroups(bands, (id) => all[id].role?.id ?? "", need, width)
  const text = (g: BandGroup) =>
    g.members.length === 1
      ? all[g.id]
      : {
          cidr: "",
          name: all[g.id].role?.name ?? `${g.members.length} prefixes`,
          description: all[g.id].role ? `${g.members.length} prefixes` : "",
          role: all[g.id].role,
        }
  const lines = bandLines(
    groups,
    (id) => {
      const t = text(groups.find((g) => g.id === id)!)
      return textWidth(t.name, t.description, t.cidr)
    },
    width
  )
  // Names keep to a few lines; the rows show the rest.
  const shown = few
    ? groups
    : groups.filter((g) => lines[g.id].line < (expanded ? MAX_LINES : 2))
  const depth = Math.max(-1, ...shown.map((g) => lines[g.id].line)) + 1
  const named = shown.reduce((n, g) => n + g.members.length, 0)
  return (
    <section aria-label="Prefixes">
      <div className="relative" style={{ height: depth * LABEL_H }}>
        {shown.map((g) => {
          const { cidr, name, description, role } = text(g)
          const { left, line } = lines[g.id]
          // Moved in from the right edge: the name ends at its line.
          const moved = left < g.start * width - 1
          const one = g.members.length === 1
          const note = !one
            ? ""
            : g.id in labels
              ? insideNote(labels[g.id])
              : "Prefix"
          return (
            <DropdownMenu key={g.id}>
              <Tooltip disableHoverableContent>
                <TooltipTrigger asChild>
                  <DropdownMenuTrigger asChild>
                    <button
                      type="button"
                      data-holder={one ? g.id : undefined}
                      aria-label={[
                        cidr,
                        name === cidr ? "" : name,
                        description,
                        note,
                      ]
                        .filter(Boolean)
                        .join(", ")}
                      className={cn(
                        "absolute cursor-pointer overflow-hidden rounded-[2px] pt-1 text-left text-xs leading-4 whitespace-nowrap outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring",
                        moved && "text-right"
                      )}
                      style={{
                        left,
                        // As wide as its block, or its name when that is
                        // wider - never on into the space after it.
                        width:
                          Math.max(
                            (g.end - g.start) * width,
                            textWidth(name, description, cidr)
                          ) - 4,
                        top: line * LABEL_H,
                        height: LABEL_H - 2,
                      }}
                    >
                      {g.members.map((m) => (
                        <RoleLine
                          key={m.id}
                          role={role}
                          style={{
                            left: m.start * width - left,
                            right: "auto",
                            width: Math.max(3, (m.end - m.start) * width - 1),
                          }}
                        />
                      ))}
                      <span
                        className={cn("flex gap-2", moved && "justify-end")}
                      >
                        <span className={cn(name === cidr && "font-mono")}>
                          {name}
                        </span>
                        <span className="truncate text-muted-foreground">
                          {description}
                        </span>
                      </span>
                      {cidr && name !== cidr && (
                        <span className="block font-mono text-[11px] text-muted-foreground">
                          {cidr}
                        </span>
                      )}
                    </button>
                  </DropdownMenuTrigger>
                </TooltipTrigger>
                <TooltipContent
                  variant="panel"
                  className={cn(
                    NO_FADE,
                    "flex-col items-start gap-1 whitespace-nowrap"
                  )}
                >
                  {g.members.slice(0, MAX_LISTED).map((m) => (
                    <span key={m.id} className="flex items-center gap-2">
                      <span className="font-mono font-medium">
                        {all[m.id].cidr}
                      </span>
                      {one && role && <RolePills roles={[role]} />}
                      {!one && (
                        <span className="max-w-60 truncate text-muted-foreground">
                          {all[m.id].role
                            ? all[m.id].description
                            : all[m.id].name !== all[m.id].cidr &&
                              all[m.id].name}
                        </span>
                      )}
                    </span>
                  ))}
                  {g.members.length > MAX_LISTED && (
                    <span className="text-muted-foreground">
                      and {g.members.length - MAX_LISTED} more
                    </span>
                  )}
                  {one && (role ? description : name !== cidr && name) && (
                    <span className="max-w-72 truncate">
                      {role ? description : name}
                    </span>
                  )}
                  {note && (
                    <span className="text-muted-foreground">{note}</span>
                  )}
                </TooltipContent>
              </Tooltip>
              <DropdownMenuContent align="start" className="w-max">
                {g.members.slice(0, MAX_LISTED).map((m) => (
                  <DropdownMenuItem key={m.id} asChild>
                    <Link to="/prefixes/$id" params={{ id: m.id }}>
                      <ArrowUpRight className="h-3.5 w-3.5" />
                      <MenuLabel verb="Open" cidr={all[m.id].cidr} />
                    </Link>
                  </DropdownMenuItem>
                ))}
                {one && isDescendable(cidr) && (
                  <DropdownMenuItem onSelect={() => onZoom(cidr)}>
                    <ZoomIn className="h-3.5 w-3.5" />
                    <MenuLabel verb="Zoom into" cidr={cidr} />
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          )
        })}
      </div>
      {(expanded || every.length > named) && (
        <Button
          type="button"
          variant="ghost"
          size="xs"
          aria-expanded={expanded}
          className="-ml-2 text-muted-foreground"
          onClick={() => onExpand(!expanded)}
        >
          <ChevronDown className={cn("size-3", expanded && "rotate-180")} />
          {expanded ? "Only main roles" : "Show more names"}
        </Button>
      )}
    </section>
  )
}

/** What is on this map, drawn as the map draws it - never a state that isn't
 * there. The roles follow as their pills. */
function Legend({ data }: { data?: SpaceMapData }) {
  const cells = data?.rows.flatMap((r) => r.cells) ?? []
  const kinds = new Set(cells.map(cellKind))
  const filled = data?.rows.flatMap((r) => r.filled ?? []) ?? []
  const has = {
    available:
      kinds.has("available") ||
      !!data?.rows.some((r) => r.runs && r.available_count),
    prefix: kinds.has("prefix") || filled.some((f) => f[3] === null && f[4]),
    overlaps:
      kinds.has("overlaps") || filled.some((f) => f[3] === null && !f[4]),
    reserved: kinds.has("reserved") || filled.some((f) => f[3] === "reserved"),
    unavailable:
      kinds.has("unavailable") ||
      kinds.has("used") ||
      filled.some((f) => f[3] === "hidden" || f[3] === "used"),
    stray: !!data?.rows.some((r) => r.dirty_count > 0),
    range: !!data?.rows.some((r) => r.ranged_count > 0),
  }
  const swatch = "relative h-3 w-5 overflow-hidden rounded-sm ring-1 ring-inset"
  const green = cn(swatch, FREE_FILL, "ring-emerald-300 dark:ring-emerald-800")
  const item = (key: string, mark: ReactElement, text: string) => (
    <span key={key} className="inline-flex items-center gap-1.5">
      {mark}
      {text}
    </span>
  )
  return (
    <div
      aria-label="Legend"
      className="flex flex-wrap items-center gap-3 text-[11px] text-muted-foreground"
    >
      {has.available &&
        item("available", <span className={green} />, "Available")}
      {has.prefix &&
        item(
          "prefix",
          <span className={cn(swatch, USED_FILL, "ring-foreground/60")} />,
          "Prefix"
        )}
      {has.overlaps &&
        item(
          "overlaps",
          <span className={cn(swatch, "bg-background ring-border")}>
            <span
              className={cn("absolute inset-y-0 left-1 w-1.5", USED_FILL)}
              style={{ opacity: 0.5 }}
            />
          </span>,
          "Overlaps a prefix"
        )}
      {(has.reserved || has.unavailable) &&
        item(
          "closed",
          <span className={cn(swatch, "bg-muted/35 ring-border")} />,
          has.unavailable ? "Unavailable" : "Reserved"
        )}
      {has.stray &&
        item(
          "stray",
          <span
            className={cn(
              green,
              "num inline-flex items-center justify-end pr-0.5 text-[8px] font-semibold text-emerald-700/70 dark:text-emerald-300/70"
            )}
          >
            3
          </span>,
          "Stray IPs"
        )}
      {has.range &&
        item(
          "range",
          <span className={green}>
            <span className={cn(RANGE_STRIP, "left-1 w-2.5")} />
          </span>,
          "IP range"
        )}
    </div>
  )
}
