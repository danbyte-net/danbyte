import type {
  SitePlan,
  SitePlanBlock,
  SitePlanGapRow,
  SitePlanGroup,
  SitePlanPrefixRow,
} from "@/lib/api"
import { ipToBigInt, parseCidr } from "@/lib/prefix-tree"

// The geometry of an address map (components/address-bands.tsx): where each
// block sits on a line of a given width. Free of React, so it is testable.

/** The narrowest a block is drawn: wide enough to see and to click. */
export const MIN_BAND = 36
/** The narrowest a label inside a block is drawn. */
export const MIN_NESTED = 12
/** The most width a small block gets for its name. */
const MAX_NAMED = 96
/** What a band keeps free around its text. */
export const BAND_PAD = 14

/** About how wide text is drawn, so a name shows whole or not at all. */
export const textWidth = (s: string, mono: boolean) =>
  s.length * (mono ? 6.7 : 7.4)

/** The narrowest a run drawn as one is: its count shows. */
const MIN_MANY = 56

/** The narrowest a bar of joined blocks is drawn. */
const MIN_BAR = 160

export interface Span {
  start: bigint
  /** Inclusive. */
  end: bigint
}

/** Something on the scale with a width it must not fall below. */
export type ScaleItem = Span & { min: number }

const size = (s: Span) => Number(s.end - s.start + 1n)

export function cidrSpan(cidr: string): Span | null {
  const c = parseCidr(cidr)
  return c ? { start: c.start, end: c.end } : null
}

/**
 * Address → pixel over `range`, `width` pixels wide. Width follows size,
 * except that no item gets less than its `min`: what is too small takes the
 * difference from what has room. One scale serves every row of a bar, so a
 * block, what it is split into and the labels inside stay lined up.
 */
export function makeScale(
  range: Span,
  items: readonly ScaleItem[],
  width: number
): (addr: bigint) => number {
  const cuts = new Set<bigint>([range.start, range.end + 1n])
  for (const it of items) {
    if (it.start > range.start) cuts.add(it.start)
    if (it.end < range.end) cuts.add(it.end + 1n)
  }
  const at = [...cuts].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))
  const parts = at.slice(0, -1).map((start, i) => {
    const part = { start, end: at[i + 1] - 1n }
    const n = size(part)
    let min = 0
    for (const it of items)
      if (it.start <= part.start && part.end <= it.end)
        min = Math.max(min, (it.min * n) / size(it))
    return { ...part, n, min, px: 0 }
  })
  // More asked for than there is: every floor gives way alike.
  const asked = parts.reduce((n, p) => n + p.min, 0)
  if (asked > width) for (const p of parts) p.min *= width / asked
  let open = parts
  let left = width
  for (;;) {
    const total = open.reduce((n, p) => n + p.n, 0)
    const tight = open.filter((p) => (left * p.n) / total < p.min)
    if (!tight.length || tight.length === open.length) {
      for (const p of open)
        p.px = tight.length ? p.min : total ? (left * p.n) / total : 0
      break
    }
    for (const p of tight) {
      p.px = p.min
      left -= p.min
    }
    open = open.filter((p) => !tight.includes(p))
  }
  let x = 0
  const laid = parts.map((p) => {
    const from = x
    x += p.px
    return { ...p, x: from }
  })
  return (addr) => {
    if (addr <= range.start) return 0
    const p = laid.find((q) => addr <= q.end)
    if (!p) return x
    return p.x + (p.px * Number(addr - p.start)) / p.n
  }
}

/** Items in a row, or a run of them drawn as one. */
export type Thinned<T> = { kind: "one"; item: T } | { kind: "many"; items: T[] }

/**
 * At most about `max` things to draw from `items` (in address order): all of
 * them when they fit, else the largest ones with the runs between them as
 * one each.
 */
export function thin<T extends Span>(
  items: readonly T[],
  max: number
): Thinned<T>[] {
  if (items.length <= max) return items.map((item) => ({ kind: "one", item }))
  const keep = new Set(
    [...items]
      .sort((a, b) => size(b) - size(a))
      .slice(0, Math.max(0, Math.floor((max - 1) / 2)))
  )
  const out: Thinned<T>[] = []
  for (const item of items) {
    const last = out.at(-1)
    if (keep.has(item)) out.push({ kind: "one", item })
    else if (last?.kind === "many") last.items.push(item)
    else out.push({ kind: "many", items: [item] })
  }
  return out.map((t) =>
    t.kind === "many" && t.items.length === 1
      ? { kind: "one", item: t.items[0] }
      : t
  )
}

/** The stretches of `outer` none of `taken` (in address order) covers. */
export function holes(outer: Span, taken: readonly Span[]): Span[] {
  const out: Span[] = []
  let at = outer.start
  for (const t of taken) {
    if (t.start > at) out.push({ start: at, end: t.start - 1n })
    if (t.end >= at) at = t.end + 1n
  }
  if (at <= outer.end) out.push({ start: at, end: outer.end })
  return out
}

/** What a prefix holds, for a tooltip. */
export function insideNote(p: { prefixes: number; empty: boolean }): string {
  if (p.empty) return "Nothing in it yet"
  if (p.prefixes)
    return `${p.prefixes.toLocaleString()} prefix${p.prefixes === 1 ? "" : "es"} inside`
  return "In use"
}

// ─── A site's space ─────────────────────────────────────────────────────

/** A child, or a stretch of free space: its aligned blocks as one, `row` the
 * largest of them. */
export type PlanPiece = Span & {
  row: SitePlanPrefixRow | SitePlanGapRow
}

export interface BarBlock extends Span {
  block: SitePlanBlock
  pieces: Thinned<PlanPiece>[]
  /** Space no listed row covers: a prefix the reader may not view, or rows
   * past the cap. */
  holes: Span[]
  nested: (Span & { row: SitePlanPrefixRow })[]
}

/** What a prefix is called on a map. */
export const bandName = (row: SitePlanPrefixRow) =>
  row.reserved ? "Reserved" : (row.role?.name ?? "No role")

/** Wide enough for the piece's name, unless that is long. */
function namedWidth(p: PlanPiece): number {
  const name = p.row.kind === "gap" ? "Free" : bandName(p.row)
  const w = textWidth(name, false) + BAND_PAD + 2
  return w > MAX_NAMED ? MIN_BAND : Math.max(MIN_BAND, w)
}

/** Blocks that touch, laid out as one bar. */
export interface Bar {
  group: SitePlanGroup
  width: number
  x: (addr: bigint) => number
  parts: (
    | ({ kind: "block" } & BarBlock)
    | ({ kind: "blocks"; blocks: SitePlanBlock[] } & Span)
  )[]
}

function piece(row: PlanPiece["row"]): PlanPiece | null {
  const s = cidrSpan(row.cidr)
  return s && { ...s, row }
}

export function pieces(block: SitePlanBlock): PlanPiece[] {
  const out: PlanPiece[] = []
  const rows = block.children
    .map(piece)
    .filter((p) => p !== null)
    .sort((a, b) => (a.start < b.start ? -1 : 1))
  for (const p of rows) {
    const last = out.at(-1)
    if (
      last?.row.kind === "gap" &&
      p.row.kind === "gap" &&
      last.end + 1n === p.start
    ) {
      last.end = p.end
      if (p.row.prefixlen < last.row.prefixlen) last.row = p.row
    } else out.push(p)
  }
  return out
}

const spanOf = (items: readonly Span[]): Span => ({
  start: items[0].start,
  end: items[items.length - 1].end,
})

/** A site's joined blocks as bars on one scale per family, `width` pixels
 * for the largest. Never more pieces than there is room to click. */
export function siteBars(plan: SitePlan, width: number): Bar[] {
  const byId = new Map(plan.blocks.map((b) => [b.id, b]))
  const groups = plan.groups.flatMap((group) => {
    const blocks = group.blocks
      .map((id) => byId.get(id))
      .filter((b) => b !== undefined)
      .map((block) => ({ block, ...cidrSpan(block.cidr)! }))
    const start = ipToBigInt(group.first)
    const end = ipToBigInt(group.last)
    if (!blocks.length || start === null || end === null) return []
    return [{ group, blocks, start, end }]
  })
  const largest = { 4: 0, 6: 0 }
  for (const g of groups)
    largest[g.group.family] = Math.max(largest[g.group.family], size(g))

  return groups.map((g) => {
    const split = g.blocks.map((b) => pieces(b.block))
    const count = split.reduce((n, p) => n + Math.max(1, p.length), 0)
    const px = Math.min(
      width,
      Math.max(
        (width * size(g)) / largest[g.group.family],
        MIN_BAR,
        count * MIN_BAND
      )
    )
    const room = Math.max(1, Math.floor(px / MIN_BAND))
    const shown = thin(g.blocks, room)
    const left = Math.max(1, room - shown.length + 1)
    const all = count <= room
    // Names get their width when that leaves most of the bar to scale.
    const named =
      split.flat().reduce((n, p) => n + namedWidth(p), 0) <= px * 0.6
    const items: ScaleItem[] = []
    const parts = shown.map((t): Bar["parts"][number] => {
      if (t.kind === "many") {
        const s = spanOf(t.items)
        items.push({ ...s, min: MIN_BAND })
        return { kind: "blocks", blocks: t.items.map((b) => b.block), ...s }
      }
      const { block, start, end } = t.item
      const mine = split[g.blocks.indexOf(t.item)]
      // Room is shared by how much each block has to show.
      const share = Math.max(1, Math.floor((left * mine.length) / count))
      const drawn = thin(mine, all ? mine.length : share)
      items.push({ start, end, min: MIN_BAND })
      const single = new Set<PlanPiece>()
      for (const d of drawn) {
        if (d.kind === "one") single.add(d.item)
        const s = d.kind === "one" ? d.item : spanOf(d.items)
        const min =
          d.kind === "many" ? MIN_MANY : named ? namedWidth(d.item) : MIN_BAND
        items.push({ start: s.start, end: s.end, min })
      }
      // Labels under a child that is drawn on its own.
      const nested = block.nested.flatMap((row) => {
        const s = cidrSpan(row.cidr)
        if (!s) return []
        const inOne = [...single].some(
          (p) => p.start <= s.start && s.end <= p.end
        )
        return inOne ? [{ ...s, row }] : []
      })
      const holeSpans = holes(
        { start, end },
        drawn.map((d) => (d.kind === "one" ? d.item : spanOf(d.items)))
      )
      return {
        kind: "block",
        block,
        start,
        end,
        pieces: drawn,
        holes: holeSpans,
        nested,
      }
    })
    // Labels widen what holds them only while there is room for it.
    const labels = parts.flatMap((p) => (p.kind === "block" ? p.nested : []))
    const spare = Math.max(0, px - items.reduce((n, i) => n + i.min, 0))
    const wide = labels.map((n) => namedWidth(n))
    const fits = wide.reduce((n, w) => n + w, 0) <= spare / 2
    const least = Math.min(
      MIN_NESTED,
      Math.max(3, spare / Math.max(1, labels.length))
    )
    labels.forEach((n, i) =>
      items.push({ start: n.start, end: n.end, min: fits ? wide[i] : least })
    )
    return {
      group: g.group,
      width: px,
      x: makeScale({ start: g.start, end: g.end }, items, px),
      parts,
    }
  })
}

/** Is this the built-in Reserved status? By slug: the name is the tenant's. A
 * reserved prefix is held for later, so no child is offered in it. */
export const isReserved = (status: { slug?: string } | null | undefined) =>
  status?.slug === "reserved"
