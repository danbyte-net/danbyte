import { useEffect, useMemo, useRef, useState } from "react"
import type { ReactElement } from "react"
import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { ArrowUpRight, Plus, ZoomIn } from "lucide-react"

import { api } from "@/lib/api"
import type { PrefixRoleRef, SitePlan, SitePlanPrefixRow } from "@/lib/api"
import {
  bandName as nameOf,
  insideNote,
  pieces,
  siteBars,
} from "@/lib/address-map"
import type { Bar, PlanPiece, Span } from "@/lib/address-map"
import { bigIntToIp } from "@/lib/prefix-tree"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { cn } from "@/lib/utils"
import {
  BlockTip,
  FREE_FILL,
  LegendSwatch,
  MapBand,
  RESERVED_PAINT,
  RoleLegend,
  USED_FILL,
  rolePaint,
  roleTint,
} from "@/components/address-bands"
import type { MapAction, Paint } from "@/components/address-bands"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { AddChildDialog } from "@/components/site-address-plan"
import type { AddTarget } from "@/components/site-address-plan"
import { SPACE_MAP_LAYOUTS } from "@/components/space-map"
import { Badge } from "@/components/ui/badge"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { InfoTip } from "@/components/ui/info-tip"

// A site's address space as a map (docs/features/prefix-crud.md#site-map):
// every block at the site as a bar, blocks that touch joined into one, what
// each is split into under it, and the labels inside that. The same answer as
// the Plan view, drawn with the Map tab's bands.

const FREE_PAINT: Paint = {
  className: cn(FREE_FILL, "text-emerald-800 dark:text-emerald-300"),
}
const USED_PAINT: Paint = {
  className: cn(USED_FILL, "text-rose-800 dark:text-rose-300"),
}
const BLOCK_PAINT: Paint = { className: "bg-secondary text-foreground" }
const PLAIN_TINT: Paint = { className: "bg-muted/50 text-foreground" }

/** Row heights of a bar, top to bottom: the blocks, what they are split
 * into, what is inside that. */
const ROW = { block: 30, piece: 44, inside: 26, gap: 2 }
const PIECE_TOP = ROW.block + ROW.gap
const INSIDE_TOP = PIECE_TOP + ROW.piece
const BAR_HEIGHT = INSIDE_TOP + ROW.inside

/** Tiles the Grid layout draws per block at most. */
const MAX_TILES = 64
/** Entries a "12 more" menu lists at most. */
const MAX_MENU = 40

const paintOf = (row: SitePlanPrefixRow): Paint =>
  row.reserved ? RESERVED_PAINT : row.role ? rolePaint(row.role) : USED_PAINT

const fromTo = (s: Span, family: 4 | 6) =>
  `${bigIntToIp(s.start, family)} - ${bigIntToIp(s.end, family)}`

type OnAdd = (t: AddTarget) => void

function prefixActions(row: SitePlanPrefixRow, onAdd: OnAdd): MapAction[] {
  return [
    {
      key: "open",
      label: "Open",
      icon: <ArrowUpRight className="h-3.5 w-3.5" />,
      to: "/prefixes/$id",
      params: { id: row.id },
    },
    {
      key: "zoom",
      label: "Zoom",
      icon: <ZoomIn className="h-3.5 w-3.5" />,
      to: "/prefixes/$id",
      params: { id: row.id },
      search: { tab: "map" },
    },
    ...(row.permissions.add_child
      ? [
          {
            key: "add",
            label: "Add child",
            icon: <Plus className="h-3.5 w-3.5" />,
            onSelect: () => onAdd({ parent: row }),
          },
        ]
      : []),
  ]
}

const usedNote = (row: SitePlanPrefixRow) =>
  row.used_pct == null
    ? null
    : row.used_by === "prefixes"
      ? `${row.used_pct}% split`
      : `${row.used_pct}% used`

/** One prefix as a band. */
function PrefixBand({
  row,
  width,
  oneLine,
  paint = paintOf(row),
  name = nameOf(row),
  onAdd,
  style,
  className,
}: {
  row: SitePlanPrefixRow
  width: number
  oneLine?: boolean
  paint?: Paint
  name?: string
  onAdd: OnAdd
  style?: React.CSSProperties
  className?: string
}) {
  const inside = insideNote(row)
  const lines = [
    row.vlan && `VLAN ${row.vlan.vlan_id} ${row.vlan.name}`,
    row.site && `At ${row.site.name}`,
    inside,
    row.reserved || row.empty ? null : usedNote(row),
    row.largest_free && !row.empty && `Largest free ${row.largest_free}`,
  ]
  return (
    <MapBand
      name={name}
      cidr={row.cidr}
      description={row.description}
      width={width}
      oneLine={oneLine}
      paint={paint}
      actions={prefixActions(row, onAdd)}
      label={[row.cidr, nameOf(row), row.description, inside]
        .filter(Boolean)
        .join(", ")}
      tip={
        <BlockTip
          title={row.cidr}
          role={row.role}
          reserved={row.reserved}
          description={row.description}
          lines={[!row.role && !row.reserved && "No role", ...lines]}
        />
      }
      style={style}
      className={className}
    />
  )
}

/** Space nothing takes: a press adds a prefix there, for who may. */
function FreeBand({
  piece,
  parent,
  width,
  onAdd,
  style,
  className,
}: {
  piece: PlanPiece
  parent: SitePlanPrefixRow
  width: number
  onAdd: OnAdd
  style?: React.CSSProperties
  className?: string
}) {
  const gap = piece.row
  if (gap.kind !== "gap") return null
  // An unsplit block with addresses on it is in use, not free.
  const busy = gap.whole && !parent.empty
  const name = busy ? "In use" : gap.whole ? "Not split" : "Free"
  const cidr =
    (piece.end - piece.start + 1n).toString() ===
    (1n << BigInt((gap.family === 4 ? 32 : 128) - gap.prefixlen)).toString()
      ? gap.cidr
      : undefined
  const title = cidr ?? fromTo(piece, gap.family)
  const may = parent.permissions.add_child
  return (
    <MapBand
      name={name}
      cidr={title}
      width={width}
      paint={busy ? USED_PAINT : FREE_PAINT}
      actions={
        may
          ? [
              {
                key: "add",
                label: "Add prefix",
                onSelect: () => onAdd({ parent, gap: gap.cidr }),
              },
            ]
          : []
      }
      label={`${title}, ${name}${may ? ", add prefix" : ""}`}
      tip={
        <BlockTip
          title={title}
          lines={[
            name,
            !cidr && `Largest block ${gap.cidr}`,
            may && "Add prefix",
          ]}
        />
      }
      style={style}
      className={cn("border border-dashed border-emerald-600/40", className)}
    />
  )
}

/** Pieces too small to draw apart, as one: a press lists them. */
function MoreBand({
  rows,
  noun,
  width,
  style,
}: {
  rows: (SitePlanPrefixRow | null)[]
  noun: string
  width: number
  style?: React.CSSProperties
}) {
  const named = rows.filter((r) => r !== null)
  const name = `${named.length.toLocaleString()} ${noun}`
  return (
    <MapBand
      name={width < 70 ? `+${named.length}` : name}
      width={width}
      paint={{ className: "bg-muted text-foreground" }}
      label={name}
      tip={<BlockTip title={name} />}
      actions={named.slice(0, MAX_MENU).map((r) => ({
        key: r.id,
        label: (
          <span className="flex items-center gap-2 whitespace-nowrap">
            <span className="font-mono text-xs">{r.cidr}</span>
            <RoleLegend roles={r.role ? [r.role] : []} />
            {r.reserved && <Badge variant="outline">Reserved</Badge>}
          </span>
        ),
        to: "/prefixes/$id",
        params: { id: r.id },
      }))}
      style={style}
    />
  )
}

function BarView({ bar, onAdd }: { bar: Bar; onAdd: OnAdd }) {
  const { x } = bar
  const at = (s: Span, top: number, height: number) => ({
    position: "absolute" as const,
    left: x(s.start),
    // A hairline between neighbours, without moving either's left edge.
    width: Math.max(2, x(s.end + 1n) - x(s.start) - 1),
    top,
    height,
  })
  const w = (s: Span) => x(s.end + 1n) - x(s.start) - 1
  return (
    <div
      className="relative"
      data-slot="address-bar"
      style={{ width: bar.width, height: BAR_HEIGHT }}
    >
      {bar.parts.map((p) => {
        if (p.kind === "blocks")
          return (
            <MoreBand
              key={p.blocks[0].id}
              rows={p.blocks}
              noun="blocks"
              width={w(p)}
              style={at(p, 0, BAR_HEIGHT)}
            />
          )
        const { block } = p
        const short = block.children_more + block.gaps_more > 0
        // Reserved with nothing in it: one hatched block says it all.
        const plain = block.reserved && !p.pieces.length
        return (
          <div key={block.id} className="contents">
            <PrefixBand
              row={block}
              width={w(p)}
              oneLine={!plain}
              name={block.reserved || block.role ? nameOf(block) : ""}
              paint={
                block.reserved || block.role ? paintOf(block) : BLOCK_PAINT
              }
              onAdd={onAdd}
              style={at(p, 0, plain ? BAR_HEIGHT : ROW.block)}
            />
            {p.holes.map((h) =>
              plain || w(h) < 2 ? null : (
                <HoleBand
                  key={`h${h.start}`}
                  span={h}
                  family={block.family}
                  reserved={block.reserved}
                  short={short}
                  width={w(h)}
                  style={at(h, PIECE_TOP, ROW.piece + ROW.inside)}
                />
              )
            )}
            {p.pieces.map((t) => {
              if (t.kind === "many") {
                const s = {
                  start: t.items[0].start,
                  end: t.items[t.items.length - 1].end,
                }
                return (
                  <MoreBand
                    key={`m${s.start}`}
                    rows={t.items.map((i) =>
                      i.row.kind === "prefix" ? i.row : null
                    )}
                    noun="prefixes"
                    width={w(s)}
                    style={at(s, PIECE_TOP, ROW.piece + ROW.inside)}
                  />
                )
              }
              const { item } = t
              const { row } = item
              if (row.kind === "gap")
                return (
                  <FreeBand
                    key={`g${item.start}`}
                    piece={item}
                    parent={block}
                    width={w(item)}
                    onAdd={onAdd}
                    style={at(item, PIECE_TOP, ROW.piece + ROW.inside)}
                  />
                )
              return (
                <div key={row.id} className="contents">
                  <Inside
                    row={row}
                    span={item}
                    x={x}
                    style={at(item, INSIDE_TOP, ROW.inside)}
                  />
                  <PrefixBand
                    row={row}
                    width={w(item)}
                    onAdd={onAdd}
                    style={at(item, PIECE_TOP, ROW.piece)}
                    className="rounded-b-none"
                  />
                </div>
              )
            })}
            {p.nested.map((n) => (
              <PrefixBand
                key={n.row.id}
                row={n.row}
                width={w(n)}
                oneLine
                onAdd={onAdd}
                style={at(n, INSIDE_TOP, ROW.inside)}
              />
            ))}
          </div>
        )
      })}
    </div>
  )
}

/** Under a child: its colour carried down, solid where something in it takes
 * the space. */
function Inside({
  row,
  span,
  x,
  style,
}: {
  row: SitePlanPrefixRow
  span: Span
  x: (addr: bigint) => number
  style: React.CSSProperties & { width: number }
}) {
  const tint = row.reserved
    ? RESERVED_PAINT
    : row.role
      ? roleTint(row.role)
      : PLAIN_TINT
  const solid = paintOf(row)
  const size = span.end - span.start + 1n
  const addr = (f: number) =>
    span.start + (size * BigInt(Math.round(f * 1e9))) / 1_000_000_000n
  return (
    <span
      aria-hidden
      data-slot="inside"
      className={cn(
        "pointer-events-none overflow-hidden rounded-b-[4px] ring-1 ring-black/15 ring-inset dark:ring-white/20",
        tint.className
      )}
      style={{ ...tint.style, ...style }}
    >
      {row.spans.map(([a, b, share], i) => {
        const left = x(addr(a)) - x(span.start)
        return (
          <span
            key={i}
            className={cn("absolute inset-y-0", solid.className)}
            style={{
              ...solid.style,
              left,
              width: Math.max(2, x(addr(b)) - x(span.start) - left),
              opacity: 0.3 + 0.7 * share,
            }}
          />
        )
      })}
      {row.empty && !row.reserved && style.width >= 60 && (
        <span className="absolute inset-0 px-[7px] text-[11px] leading-[26px]">
          Empty
        </span>
      )}
    </span>
  )
}

/** Space no listed row covers. */
function HoleBand({
  span,
  family,
  reserved,
  short,
  width,
  style,
}: {
  span: Span
  family: 4 | 6
  reserved: boolean
  short: boolean
  width: number
  style: React.CSSProperties
}) {
  const name = reserved ? "Reserved" : short ? "Not listed" : "In use"
  return (
    <MapBand
      name={name}
      width={width}
      paint={reserved ? RESERVED_PAINT : short ? PLAIN_TINT : USED_PAINT}
      actions={[]}
      label={`${fromTo(span, family)}, ${name}`}
      tip={<BlockTip title={fromTo(span, family)} lines={[name]} />}
      style={style}
    />
  )
}

/** The Grid layout: a bar's pieces as equal tiles, each named. */
function GridView({
  bar,
  width,
  onAdd,
}: {
  bar: Bar
  width: number
  onAdd: OnAdd
}) {
  const columns = Math.max(2, Math.min(8, Math.floor(width / 168)))
  const tile = (width - (columns - 1) * 4) / columns
  return bar.parts
    .flatMap((p) => (p.kind === "block" ? [p.block] : p.blocks))
    .map((block) => {
      const all = pieces(block)
      return (
        <div key={block.id} className="space-y-1" data-slot="address-grid">
          <PrefixBand
            row={block}
            width={width}
            oneLine
            name={block.reserved || block.role ? nameOf(block) : ""}
            paint={block.reserved || block.role ? paintOf(block) : BLOCK_PAINT}
            onAdd={onAdd}
            style={{ height: ROW.block, width: "100%" }}
          />
          <div
            className="grid gap-1"
            style={{
              gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
            }}
          >
            {all
              .slice(0, MAX_TILES)
              .map((p) =>
                p.row.kind === "gap" ? (
                  <FreeBand
                    key={`g${p.start}`}
                    piece={p}
                    parent={block}
                    width={tile}
                    onAdd={onAdd}
                    style={{ height: ROW.piece, width: "100%" }}
                  />
                ) : (
                  <PrefixBand
                    key={p.row.id}
                    row={p.row}
                    width={tile}
                    onAdd={onAdd}
                    style={{ height: ROW.piece, width: "100%" }}
                  />
                )
              )}
          </div>
          {all.length > MAX_TILES && (
            <Link
              to="/prefixes/$id"
              params={{ id: block.id }}
              search={{ tab: "map" } as never}
              className="link text-xs"
            >
              {(all.length - MAX_TILES).toLocaleString()} more
            </Link>
          )}
        </div>
      )
    })
}

/** The site added up, and what the colours mean. */
function Summary({ plan }: { plan: SitePlan }) {
  const rows = plan.blocks.flatMap((b) => [
    b as SitePlanPrefixRow,
    ...b.children.filter((c) => c.kind === "prefix"),
    ...b.nested,
  ])
  const roles: PrefixRoleRef[] = [
    ...plan.roles,
    ...rows.flatMap((r) => (r.role && !r.reserved ? [r.role] : [])),
  ]
  const sizes = Object.fromEntries(plan.roles.map((r) => [r.id, r.size]))
  const kids = plan.blocks.flatMap((b) => b.children)
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted-foreground">
      {plan.totals.map((t) => (
        <span key={t.family} className="inline-flex gap-3 whitespace-nowrap">
          {plan.totals.length > 1 && <span>IPv{t.family}</span>}
          {t.size && (
            <span className="num font-medium text-foreground">{t.size}</span>
          )}
          {t.split_pct != null && (
            <span className="num">{Math.round(t.split_pct)}% split</span>
          )}
          {t.free && <span className="num">{t.free} free</span>}
          {t.reserved && <span className="num">{t.reserved} reserved</span>}
        </span>
      ))}
      <span className="flex flex-wrap items-center gap-2">
        <RoleLegend roles={roles} sizes={sizes} />
        {kids.some((c) => c.kind === "prefix" && !c.role && !c.reserved) && (
          <LegendSwatch paint={USED_PAINT}>No role</LegendSwatch>
        )}
        {kids.some((c) => c.kind === "gap") && (
          <LegendSwatch paint={FREE_PAINT}>Free</LegendSwatch>
        )}
        {rows.some((r) => r.reserved) && (
          <LegendSwatch paint={RESERVED_PAINT}>Reserved</LegendSwatch>
        )}
      </span>
      <InfoTip>
        Width follows size; very small blocks are drawn wider so they can be
        picked. Reserved space is left out of the split and free figures.
      </InfoTip>
    </div>
  )
}

export function SiteAddressMap({ siteId }: { siteId: string }) {
  const q = useQuery({
    queryKey: ["site-plan", siteId],
    queryFn: () => api<SitePlan>(`/api/prefixes/site-plan/?site=${siteId}`),
  })
  const { values, userSet, setPref } = useUserPrefs()
  // Aligned unless this person picked a layout themselves.
  const layout =
    userSet.includes("space_map_layout") && values.space_map_layout === "grid"
      ? "grid"
      : "aligned"
  const [adding, setAdding] = useState<AddTarget | null>(null)

  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === "undefined") return
    setWidth(el.getBoundingClientRect().width)
    const ro = new ResizeObserver(([entry]) =>
      setWidth(entry.contentRect.width)
    )
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const px = Math.max(320, Math.floor(width) || 960)
  const plan = q.data
  const bars = useMemo(() => (plan ? siteBars(plan, px) : []), [plan, px])

  let body: ReactElement
  if (q.isError) body = <QueryError error={q.error} />
  else if (!plan) body = <Loading />
  else if (!plan.blocks.length)
    body = (
      <EmptyState title="No address blocks yet.">
        Assign or add a prefix at this site.
      </EmptyState>
    )
  else
    body = (
      <>
        <div className="flex flex-wrap items-center gap-4">
          <SegmentedTabs
            label="Map layout"
            items={SPACE_MAP_LAYOUTS}
            value={layout}
            onValueChange={(v) => setPref("space_map_layout", v)}
          />
          <Summary plan={plan} />
        </div>
        {bars.map((bar) => (
          <section
            key={`${bar.group.vrf?.id ?? ""}${bar.group.first}`}
            className="space-y-1.5"
          >
            <h3 className="flex items-center gap-2 text-xs whitespace-nowrap">
              <span className="font-mono font-medium">
                {bar.group.first} - {bar.group.last}
              </span>
              <span className="num text-muted-foreground">
                {bar.group.size}
              </span>
              {bar.group.vrf && (
                <Badge variant="secondary" className="font-normal">
                  {bar.group.vrf.name}
                </Badge>
              )}
            </h3>
            {layout === "aligned" ? (
              <BarView bar={bar} onAdd={setAdding} />
            ) : (
              <GridView bar={bar} width={px} onAdd={setAdding} />
            )}
          </section>
        ))}
        {plan.blocks_more > 0 && (
          <p className="text-sm text-muted-foreground">
            and{" "}
            <Link
              to="/prefixes"
              search={{ site: siteId } as never}
              className="link"
            >
              {plan.blocks_more.toLocaleString()} more
            </Link>
          </p>
        )}
      </>
    )

  return (
    <div
      ref={ref}
      role="region"
      aria-label="Address map"
      className="min-w-0 space-y-5"
    >
      {body}
      {adding && (
        <AddChildDialog
          target={adding}
          siteId={siteId}
          onClose={() => setAdding(null)}
        />
      )}
    </div>
  )
}

/** The map over the page it was asked from, with the way to the site's own. */
export function SiteAddressMapDialog({
  site,
  onClose,
}: {
  site: { id: string; name: string }
  onClose: () => void
}) {
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        size="6xl"
        aria-describedby={undefined}
        className="max-h-[85vh] overflow-y-auto"
      >
        <DialogHeader>
          <DialogTitle className="flex items-center gap-3">
            {site.name} address space
            <Link
              to="/sites/$id"
              params={{ id: site.id }}
              search={{ tab: "prefixes", view: "map" } as never}
              className="link text-xs font-normal"
            >
              Open full page
            </Link>
          </DialogTitle>
        </DialogHeader>
        <SiteAddressMap siteId={site.id} />
      </DialogContent>
    </Dialog>
  )
}
