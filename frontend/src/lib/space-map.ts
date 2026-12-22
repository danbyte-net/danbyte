import type { SpaceMapCell, SpaceMapLabel } from "@/lib/api"
import { bigIntToIp, contains, parseCidr } from "@/lib/prefix-tree"

// Behaviour of the prefix space map (components/space-map.tsx), kept free of
// React so the click/zoom rules are testable on their own.

/** An existing prefix the map can link to. */
export interface SpaceMapPrefixRef {
  cidr: string
  id: string
}

export type SpaceMapAction =
  | { kind: "zoom"; cidr: string }
  | { kind: "open"; prefix: SpaceMapPrefixRef }
  | { kind: "new-prefix"; cidr: string }
  | { kind: "new-ip"; cidr: string }

/** A parsed CIDR, or null when it doesn't parse or its prefix length is out
 * of range for its family. */
function parsed(cidr: string) {
  const c = parseCidr(cidr)
  if (!c || !Number.isInteger(c.prefixlen)) return null
  return c.prefixlen <= (c.family === 4 ? 32 : 128) ? c : null
}

/** A block can be mapped deeper only while it can still split: IPv4 above
 * /31 (the map stops at /31), IPv6 above /128. */
export function isDescendable(cidr: string): boolean {
  const c = parsed(cidr)
  if (!c) return false
  return c.prefixlen < (c.family === 4 ? 31 : 128)
}

/** Separates the blocks of a zoom path in the `?zoom=` search param. */
const ZOOM_SEP = ","

/**
 * The zoom path from the `?zoom=` search param: the blocks the operator
 * zoomed through, outermost first. Each must sit strictly inside the one
 * before it (the first inside `root`); the path is cut at the first block
 * that doesn't, so a stale or hand-edited link still lands somewhere real.
 */
export function parseZoomPath(raw: unknown, root: string): string[] {
  if (typeof raw !== "string" || !raw) return []
  let outer = parsed(root)
  const path: string[] = []
  for (const part of raw.split(ZOOM_SEP)) {
    const cidr = part.trim()
    const c = parsed(cidr)
    if (!outer || !c || !contains(outer, c) || !isDescendable(cidr)) break
    path.push(cidr)
    outer = c
  }
  return path
}

/** Does block `outer` hold `inner`, or is it the same block? */
export function holdsBlock(outer: string, inner: string): boolean {
  if (outer === inner) return true
  const o = parsed(outer)
  const i = parsed(inner)
  return !!o && !!i && contains(o, i)
}

/** The block of `len` bits that holds `cidr` (its supernet), or null when
 * `len` isn't shorter than the block's own length. */
export function supernetOf(cidr: string, len: number): string | null {
  const c = parsed(cidr)
  if (!c || !Number.isInteger(len) || len < 0 || len >= c.prefixlen) return null
  const host = BigInt((c.family === 4 ? 32 : 128) - len)
  return `${bigIntToIp((c.start >> host) << host, c.family)}/${len}`
}

/**
 * The blocks a prefix's map can zoom out through, one bit at a time:
 * from `outer` (its outermost master) down to the prefix itself, outermost
 * first. Empty when `outer` doesn't hold it.
 */
export function outerLevels(cidr: string, outer: string): string[] {
  const c = parsed(cidr)
  const o = parsed(outer)
  if (!c || !o || !contains(o, c)) return []
  const levels: string[] = []
  for (let len = o.prefixlen; len < c.prefixlen; len++) {
    const block = supernetOf(cidr, len)
    if (block) levels.push(block)
  }
  return [...levels, cidr]
}

/** The `?out=` view of a prefix's map: a block that holds the prefix, inside
 * its outermost master - or null for a value that isn't one. */
export function parseOutView(
  raw: unknown,
  cidr: string,
  outer: string | null
): string | null {
  if (typeof raw !== "string" || !raw || !outer) return null
  return outerLevels(cidr, outer).slice(0, -1).includes(raw) ? raw : null
}

/** The `index`-th block of `prefixlen` bits inside `root`, as a CIDR. */
export function blockAt(
  root: string,
  prefixlen: number,
  index: number
): string {
  const r = parsed(root)
  if (!r || prefixlen < r.prefixlen) return root
  const host = BigInt((r.family === 4 ? 32 : 128) - prefixlen)
  const start = r.start + (BigInt(index) << host)
  return `${bigIntToIp(start, r.family)}/${prefixlen}`
}

/** The run of a deep row holding cell `index` (runs are sorted). */
export function runAt<T extends readonly [number, number, ...unknown[]]>(
  runs: readonly T[],
  index: number
): T | null {
  let lo = 0
  let hi = runs.length - 1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    const run = runs[mid]
    if (index < run[0]) hi = mid - 1
    else if (index > run[1]) lo = mid + 1
    else return run
  }
  return null
}

/** The `?zoom=` value for a path (undefined drops the param). */
export function zoomParam(path: string[]): string | undefined {
  return path.length ? path.join(ZOOM_SEP) : undefined
}

/** The prefix a used cell links to: the most specific one covering it (full),
 * or the first child inside it (partial). */
export function cellPrefix(cell: SpaceMapCell): SpaceMapPrefixRef | null {
  const cidr = cell.overlap_with[0]
  return cell.used && cidr && cell.prefix_id
    ? { cidr, id: cell.prefix_id }
    : null
}

/**
 * What a cell is. One rule for the whole map, with or without roles:
 *
 * - available: a prefix can be made here, in free space or in an empty part
 *   of a prefix.
 * - prefix: the cell is a prefix.
 * - overlaps: smaller prefixes sit in it, so it can't become one itself.
 * - used: in a subnet that is in use - neither a container nor split up.
 * - reserved: held for later. unavailable: a prefix the reader may not view.
 */
export type SpaceMapCellKind =
  "available" | "prefix" | "overlaps" | "reserved" | "used" | "unavailable"

export function cellKind(cell: SpaceMapCell): SpaceMapCellKind {
  if (cell.closed === "hidden") return "unavailable"
  if (cell.closed) return cell.closed
  if (cell.exact) return "prefix"
  return cell.state === "free" || cell.room ? "available" : "overlaps"
}

/**
 * What a cell offers, in menu order. A cell with a single action runs it on
 * click; a cell with several opens a menu.
 *
 * - available: a new prefix, an IP, the prefix it is in, zoom in.
 * - prefix: open it, zoom in.
 * - used and reserved space: the same without a new prefix.
 * - overlaps: zoom in - its room is one level down. In a prefix, open
 *   that one too.
 */
export function cellActions(
  cell: SpaceMapCell,
  {
    allowPrefix = true,
    allowIp = true,
  }: { allowPrefix?: boolean; allowIp?: boolean } = {}
): SpaceMapAction[] {
  const zoom: SpaceMapAction[] = isDescendable(cell.cidr)
    ? [{ kind: "zoom", cidr: cell.cidr }]
    : []
  const prefix = cellPrefix(cell)
  const open: SpaceMapAction[] = prefix ? [{ kind: "open", prefix }] : []
  if (cell.state === "partial") return zoom.length ? zoom : open
  const kind = cellKind(cell)
  if (
    kind !== "available" &&
    ((kind !== "reserved" && kind !== "used") || cell.exact)
  )
    return [...open, ...zoom]
  return [
    ...(allowPrefix && kind === "available"
      ? [{ kind: "new-prefix" as const, cidr: cell.cidr }]
      : []),
    ...(allowIp ? [{ kind: "new-ip" as const, cidr: cell.cidr }] : []),
    ...open,
    ...zoom,
  ]
}

/** Share of a block in use, as a short percentage ("25%", "<1%"). */
export function formatUsed(fraction: number): string {
  if (fraction <= 0) return "0%"
  if (fraction >= 1) return "100%"
  if (fraction < 0.01) return "<1%"
  if (fraction > 0.99) return ">99%"
  return `${Math.round(fraction * 100)}%`
}

/** The IP ranges a cell holds, as a tooltip clause (or ""). */
function rangeNote(cell: SpaceMapCell): string {
  const n = cell.range_count
  if (n === 0) return ""
  if (n === 1 && cell.ranges.length) return ` · range ${cell.ranges[0]}`
  return ` · ${n} ranges`
}

/** What a labelled prefix holds. */
export function insideNote(p: { prefixes: number; empty: boolean }): string {
  if (p.empty) return "Nothing in it yet"
  if (p.prefixes)
    return `${p.prefixes.toLocaleString()} prefix${p.prefixes === 1 ? "" : "es"} inside`
  return "In use"
}

/** The tooltip line under a cell's CIDR. `label` is the labelled prefix the
 * cell is or sits in. */
export function cellNote(cell: SpaceMapCell, label?: SpaceMapLabel): string {
  const holder = cell.exact ? undefined : cell.overlap_with[0]
  const inside = holder ? ` in ${holder}` : ""
  switch (cellKind(cell)) {
    case "unavailable":
      return "Unavailable"
    case "used":
      return `In use by ${holder ?? "a prefix"}`
    case "reserved":
      return `Reserved${inside}`
    case "prefix":
      return label?.cidr === cell.cidr ? insideNote(label) : "Prefix"
    case "overlaps": {
      if (cell.state !== "partial") return `Overlaps smaller prefixes${inside}`
      const more =
        cell.overlap_count > cell.overlap_with.length
          ? ` +${cell.overlap_count - cell.overlap_with.length}`
          : ""
      // A prefix the reader may not view takes space unnamed.
      return `Overlaps ${
        cell.overlap_with.length
          ? `${cell.overlap_with.join(", ")}${more}`
          : "a prefix"
      } · ${formatUsed(cell.used_fraction)} used${rangeNote(cell)}`
    }
    default:
      return `Available${inside}${
        cell.ip_count
          ? ` · ${cell.ip_count} IP${cell.ip_count === 1 ? "" : "s"} inside`
          : ""
      }${rangeNote(cell)}`
  }
}

export interface LabelBand {
  id: string
  /** Fractions of the root. */
  start: number
  end: number
  /** How many labelled prefixes hold it: its line, from the top. */
  depth: number
  /** The one right around it. */
  parent: string | null
}

/**
 * A line per band so no two names collide: each goes on the first line, below
 * the prefix it is in, where its block or its name - whichever is wider - is
 * clear. `need` is the name's width.
 */
export function bandLines(
  bands: readonly LabelBand[],
  need: (id: string) => number,
  width: number
): Record<string, { line: number; left: number }> {
  const out: Record<string, { line: number; left: number }> = {}
  const taken: [number, number][][] = []
  for (const b of bands) {
    const wide = Math.max((b.end - b.start) * width, need(b.id))
    const left = Math.max(0, Math.min(b.start * width, width - wide))
    let line = b.parent ? out[b.parent].line + 1 : 0
    while (taken[line]?.some(([x, y]) => left < y && x < left + wide)) line++
    ;(taken[line] ??= []).push([left, left + wide])
    out[b.id] = { line, left }
  }
  return out
}

/** One name above the rows: a prefix, or neighbours too small for a name each. */
export interface BandGroup extends LabelBand {
  /** Its prefixes, in address order. */
  members: LabelBand[]
}

/**
 * The names of a map with too many prefixes to name each: the outermost ones,
 * and neighbours of the same `kind` whose names don't fit one after the other
 * under one name.
 */
export function bandGroups(
  bands: readonly LabelBand[],
  kind: (id: string) => string,
  need: (id: string) => number,
  width: number
): BandGroup[] {
  const outer = bands.filter((b) => b.depth === 0)
  const out: (BandGroup & { small: boolean })[] = []
  outer.forEach((b, i) => {
    const small = need(b.id) > ((outer.at(i + 1)?.start ?? 1) - b.start) * width
    const last = out.at(-1)
    if (small && last?.small && kind(last.id) === kind(b.id)) {
      last.members.push(b)
      last.end = b.end
    } else out.push({ ...b, members: [b], small })
  })
  return out
}

/** Where the labelled prefixes inside `root` sit, outermost first. */
export function labelBands(
  root: string,
  labels: Readonly<Record<string, { cidr: string }>>
): LabelBand[] {
  const r = parsed(root)
  if (!r) return []
  const total = Number(r.end - r.start + 1n)
  const rows = Object.entries(labels)
    .flatMap(([id, l]) => {
      const c = parsed(l.cidr)
      return c && contains(r, c) ? [{ id, c }] : []
    })
    .sort((a, b) =>
      a.c.start < b.c.start
        ? -1
        : a.c.start > b.c.start
          ? 1
          : a.c.prefixlen - b.c.prefixlen
    )
  const open: { id: string; end: bigint }[] = []
  return rows.map(({ id, c }) => {
    while (open.length && open[open.length - 1].end < c.start) open.pop()
    const band = {
      id,
      start: Number(c.start - r.start) / total,
      end: Number(c.end + 1n - r.start) / total,
      depth: open.length,
      parent: open.at(-1)?.id ?? null,
    }
    open.push({ id, end: c.end })
    return band
  })
}
