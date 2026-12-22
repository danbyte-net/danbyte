import type {
  PrefixRoleRef,
  SitePlan,
  SitePlanBlock,
  SitePlanGapRow,
  SitePlanGroup,
  SitePlanPrefixRow,
} from "@/lib/api"
import { bigIntToIp, ipToBigInt, parseCidr } from "@/lib/prefix-tree"

// A site's address plan laid out (components/site-address-plan.tsx): the rows
// of each stretch of address space and the segments of its bar. Free of React.

/** Is this the built-in Reserved status? By slug: the name is the tenant's. A
 * reserved prefix is held for later, so no child is offered in it. */
export const isReserved = (status: { slug?: string } | null | undefined) =>
  status?.slug === "reserved"

/** The narrowest a bar is drawn, in percent of the widest. */
const MIN_BAR = 12

interface Span {
  start: bigint
  /** Inclusive. */
  end: bigint
}

export type PlanRow = (
  | SitePlanPrefixRow
  /** Free space: blocks that touch as one, `cidr` the largest of them. */
  | SitePlanGapRow
) & {
  key: string
  /** A CIDR, or from - to where free space is not one block. */
  label: string
  span: Span
  /** 0 a block, 1 and 2 what is inside it. */
  depth: number
  block: SitePlanBlock
}

const range = (s: Span, family: 4 | 6) =>
  `${bigIntToIp(s.start, family)} - ${bigIntToIp(s.end, family)}`

/** A piece of a bar, in percent of it. Later ones lie over earlier ones. */
export interface Segment {
  /** Its row, and the prefixes holding it. */
  path: string[]
  left: number
  width: number
  label: string
  /** What it is, for the tooltip. */
  note: string
  role: PrefixRoleRef | null
  description: string
  /** A role's colour, or mid grey where space is taken without one; null is
   * the plain track. */
  fill: string | null
  /** The fill is that of the prefix holding it, which it lies over. */
  inherits: boolean
  /** Free space a press can add in. */
  add: Extract<PlanRow, { kind: "gap" }> | null
}

/** Blocks that touch, in one VRF. */
export interface Stretch {
  key: string
  group: SitePlanGroup
  /** Set when it is one block: the heading stands for its row. */
  only: SitePlanBlock | null
  rows: PlanRow[]
  segments: Segment[]
  /** In percent of the site's largest stretch of the family. */
  width: number
  /** Rows past the caps, each counted on its own. */
  more: { prefixes: number; free: number }
}

/** A block's rows: free space that touches is one row, and the unsplit whole
 * of a block none. */
function childRows(block: SitePlanBlock): PlanRow[] {
  const rows: PlanRow[] = []
  for (const c of block.children) {
    const span = parseCidr(c.cidr)
    if (!span || (c.kind === "gap" && c.whole)) continue
    const last = rows.at(-1)
    if (
      c.kind === "gap" &&
      last?.kind === "gap" &&
      last.span.end + 1n === span.start
    ) {
      last.span = { start: last.span.start, end: span.end }
      last.label = range(last.span, c.family)
      if (c.prefixlen < last.prefixlen) {
        last.cidr = c.cidr
        last.prefixlen = c.prefixlen
      }
    } else
      rows.push({
        ...c,
        key: c.kind === "gap" ? `gap-${c.cidr}` : c.id,
        label: c.cidr,
        span,
        block,
      })
  }
  return rows
}

/** The stretches of `outer` none of `taken` (in address order) covers. */
function holes(outer: Span, taken: readonly Span[]): Span[] {
  const out: Span[] = []
  let at = outer.start
  for (const t of taken) {
    if (t.start > at) out.push({ start: at, end: t.start - 1n })
    if (t.end >= at) at = t.end + 1n
  }
  if (at <= outer.end) out.push({ start: at, end: outer.end })
  return out
}

function blockSegments(
  top: PlanRow & SitePlanPrefixRow,
  /** The only block of its stretch. */
  alone: boolean,
  rows: readonly PlanRow[],
  place: (s: Span) => { left: number; width: number }
): Segment[] {
  const { block } = top
  const split = block.children.some((c) => c.kind === "prefix")
  const paint = (r: SitePlanPrefixRow) =>
    r.reserved ? null : r.role?.color || "used"
  let holder = ""
  let under: string | null = null
  const out = [top, ...rows].map((r): Segment => {
    const free = r.kind === "gap"
    if (r.depth === 1) {
      holder = r.key
      under = free ? null : paint(r)
    }
    let fill = free ? null : paint(r)
    // A block shows what it is split into; empty on its own, it is all free.
    if (r.depth === 0 && fill === "used" && (split || (alone && top.empty)))
      fill = null
    // Without a label of its own, it reads as part of what holds it.
    const inherits = r.depth === 2 && fill === "used"
    if (inherits) fill = under
    return {
      path: [...new Set([block.id, r.depth === 2 ? holder : r.key, r.key])],
      ...place(r.span),
      label: r.label,
      note: free ? "Free" : r.reserved ? "Reserved" : r.role ? "" : "No role",
      role: free || r.reserved ? null : r.role,
      description: free ? "" : r.description,
      fill,
      inherits,
      add: free && block.permissions.add_child ? r : null,
    }
  })
  // Space no row covers: a prefix the reader may not view, or - past the caps
  // - one of the rows left out, which may as well be free.
  const cut = block.children_more + block.gaps_more > 0
  if (split && !block.reserved)
    for (const s of holes(
      top.span,
      rows.filter((r) => r.depth === 1).map((r) => r.span)
    ))
      out.push({
        path: [block.id],
        ...place(s),
        label: range(s, block.family),
        note: cut ? "Not listed" : "In use",
        role: null,
        description: "",
        fill: cut ? null : "used",
        inherits: false,
        add: null,
      })
  return out
}

/** The site's stretches of address space, on one scale per family. */
export function siteStretches(plan: SitePlan): Stretch[] {
  const byId = new Map(plan.blocks.map((b) => [b.id, b]))
  const sizes = plan.groups.map((g) => {
    const a = ipToBigInt(g.first)
    const b = ipToBigInt(g.last)
    return a === null || b === null ? null : { start: a, end: b }
  })
  const size = (s: Span) => Number(s.end - s.start + 1n)
  const widest = (family: 4 | 6) =>
    Math.max(
      ...sizes.map((s, i) =>
        s && plan.groups[i].family === family ? size(s) : 0
      )
    )
  return plan.groups.flatMap((group, i): Stretch[] => {
    const span = sizes[i]
    const blocks = group.blocks.flatMap((id) => byId.get(id) ?? [])
    if (!span || !blocks.length) return []
    const only = blocks.length === 1 ? blocks[0] : null
    const total = size(span)
    const place = (s: Span) => ({
      left: (100 * Number(s.start - span.start)) / total,
      width: (100 * size(s)) / total,
    })
    const rows: PlanRow[] = []
    const segments: Segment[] = []
    for (const block of blocks) {
      const at = parseCidr(block.cidr)
      if (!at) continue
      const own = childRows(block)
      const top = {
        ...block,
        key: block.id,
        label: block.cidr,
        span: at,
        depth: 0,
        block,
      }
      rows.push(...(only ? own : [top, ...own]))
      segments.push(...blockSegments(top, !!only, own, place))
    }
    return [
      {
        key: blocks[0].id,
        group,
        only,
        rows,
        segments,
        width: Math.max(MIN_BAR, (100 * total) / widest(group.family)),
        more: {
          prefixes: blocks.reduce((n, b) => n + b.children_more, 0),
          free: blocks.reduce((n, b) => n + b.gaps_more, 0),
        },
      },
    ]
  })
}
