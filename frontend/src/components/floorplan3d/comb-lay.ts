/**
 * The cables that leave a row of ports for the side of the rack, dressed as
 * one flat bundle (docs/architecture/racks.md → Combed bundles). Pure: it
 * says which corners each cable takes, manager-lay bends and checks them.
 *
 * A bundle is every cable between the same two rows of ports on the same
 * side. Its cables lie in a grid: columns one behind the other, rows one on
 * top of the other. The cable whose port is furthest from the side lies
 * deepest, so the ones that join later always come in front of it. Round the
 * corners the rows turn inside each other like lanes of a road, and a column
 * keeps its depth all the way. Two bundles that share a manager or a stretch
 * of the side get columns of their own. So no two ever cross.
 *
 * In one face's frame, mm, as manager-lay: `x` right, `y` back, `z` up.
 */
import type {
  LayCable,
  LayManager,
  LayPort,
  LayVertical,
  P3,
} from "./manager-lay"

/** One cable's corners in its bundle: along the lane at its first port, down
 * (up) the side and along the lane at its other port. */
export interface Combed {
  i: number
  /** From the one lane to the other. */
  side: P3[]
  /** The same outside the others and in front of them, the nearest first. */
  others: P3[][]
}

/** Rows a bundle has where no manager holds it. */
const LOOSE_ROWS = 4
/** Ports of one device's rows stand closer than this. */
const ROW_APART = 22
/** A row of ports to the first cable over or under it. */
const OFF_PORTS = 9
/** How much closer it may come where the bends need the height. */
const NEARER = 6
/** With this much height the bundle goes into the vertical manager, with less
 * it stays in front of it. */
const INTO = 420
/** How much a bundle dips from its depth at the managers into the vertical
 * one behind them, and what two bends of 45 degrees stagger by. */
const STAGGER = Math.tan(Math.PI / 8)

interface Zone {
  /** The lowest and highest row. */
  low: number
  high: number
  /** The ports are above it. */
  above: boolean
  /** How deep a cable may lie here, and how far out. */
  back: number
  out: number
  holds?: (y: number, z: number) => boolean
}

interface Bundle {
  list: { c: LayCable; i: number; far: number }[]
  s: 1 | -1
  v: LayVertical
  a: Zone
  b: Zone
  rows: number
  pitch: number
  /** What it takes up: to the sides at each end, and in height. */
  spans: { z0: number; z1: number; x0: number; x1: number }[]
  into: boolean
}

export function comb(
  cables: readonly { c: LayCable; i: number }[],
  managers: ReadonlyMap<string, LayManager>,
  verticals: ReadonlyMap<string, LayVertical>,
  front: number,
  gap: { cable: number; metal: number }
): Combed[][] {
  const levels = portRows(cables.map((o) => o.c))
  const groups = new Map<string, { c: LayCable; i: number }[]>()
  for (const o of cables) {
    const { c } = o
    const v = c.via.up ? verticals.get(c.via.up) : undefined
    if (!v || v.open !== "front" || !c.b || c.via.through) continue
    const held = [c.via.a, c.via.b].map((k) => (k ? managers.get(k) : null))
    if (held.some((m) => m && m.slots.some((slot) => slot.wall > 0))) continue
    const key = [c.a, c.b]
      .map((e, n) => `${held[n]?.key ?? ""}@${levels(e.p[2])}`)
      .join("|")
    const name = `${v.key}|${key}|${c.bundle ?? ""}`
    const list = groups.get(name)
    if (list) list.push(o)
    else groups.set(name, [o])
  }
  const bundles = [...groups.values()].flatMap(
    (list) => bundleOf(list, managers, verticals, levels, front, gap) ?? []
  )
  // The thickest first, from the top down: one lies in front, the next behind.
  bundles.sort(
    (p, q) =>
      q.list.length - p.list.length ||
      q.a.high + q.b.high - p.a.high - p.b.high ||
      q.s - p.s
  )
  return placed(bundles, gap)
}

/** Which device's rows of ports a height belongs to: their middle. */
function portRows(cables: readonly LayCable[]) {
  const zs = [
    ...new Set(
      cables.flatMap((c) => (c.b ? [c.a.p[2], c.b.p[2]] : [c.a.p[2]]))
    ),
  ].sort((p, q) => p - q)
  const rows: number[][] = []
  for (const z of zs) {
    const last = rows.at(-1)
    if (last && z - last[last.length - 1] < ROW_APART) last.push(z)
    else rows.push([z])
  }
  const of = (z: number) =>
    rows.findIndex((r) => z >= r[0] - 0.01 && z <= r[r.length - 1] + 0.01)
  of.rows = rows
  return of
}

function bundleOf(
  list: { c: LayCable; i: number }[],
  managers: ReadonlyMap<string, LayManager>,
  verticals: ReadonlyMap<string, LayVertical>,
  levels: ReturnType<typeof portRows>,
  front: number,
  gap: { cable: number; metal: number }
): Bundle | null {
  const { c } = list[0]
  const v = verticals.get(c.via.up!)!
  const s = v.x0 + v.x1 > 0 ? 1 : -1
  const r = Math.max(...list.map((o) => o.c.r))
  const pitch = 2 * r + gap.cable + 0.01
  const need = r + gap.metal + 0.05
  const mid = (e: LayPort) => {
    const row = levels.rows[levels(e.p[2])]
    return (row[0] + row[row.length - 1]) / 2
  }
  const bend = Math.max(...list.map((o) => o.c.bend))
  const zone = (e: LayPort, key: string | null, toward: number): Zone => {
    const m = key ? managers.get(key) : undefined
    const out = front + need
    if (m) {
      const rear = Math.min(m.y1, ...m.slots.map((o) => o.y1))
      return {
        low: m.z0 + need,
        high: m.z1 - need,
        above: e.p[2] > (m.z0 + m.z1) / 2,
        back: rear - need,
        out: Math.max(out, m.y0 + need),
        // A ring's corners are round: nothing lies right in them.
        holds: (y, z) =>
          m.rings.every((g) => {
            const round = Math.max(0, g.corner - need)
            const dy = Math.max(
              g.y0 + need + round - y,
              y - g.y1 + need + round
            )
            const dz = Math.max(
              g.z0 + need + round - z,
              z - g.z1 + need + round
            )
            return dy <= 0 || dz <= 0 || Math.hypot(dy, dz) <= round
          }),
      }
    }
    // Right by these ports, on the side it goes to.
    const row = levels.rows[levels(e.p[2])]
    const down = toward < e.p[2]
    const from = down ? row[0] : row[row.length - 1]
    const high = (LOOSE_ROWS - 1) * pitch
    const near = OFF_PORTS
    return {
      low: down ? from - near - high : from + near,
      high: down ? from - near : from + near + high,
      above: down,
      back: -need - 1,
      out,
    }
  }
  const b = c.b!
  const za = zone(c.a, c.via.a, mid(b))
  const zb = zone(b, c.via.b, mid(c.a))
  // The innermost turns round twice in this height: where it is short, the
  // loose end moves closer to its ports.
  const down = za.low > zb.low
  const short = 2 * bend + 1 - (down ? za.low - zb.high : zb.low - za.high)
  if (short > 0 && short <= NEARER) {
    const nearer = (z: Zone, by: number) => {
      z.low += by
      z.high += by
    }
    if (!c.via.b) nearer(zb, down ? -short : short)
    else if (!c.via.a) nearer(za, down ? short : -short)
  }
  const rows = Math.floor(
    Math.min(za.high - za.low, zb.high - zb.low) / pitch + 1e-6
  )
  if (rows < 0) return null
  const far = (o: LayCable) => -s * (o.a.p[0] + o.b!.p[0])
  const span = (e: "a" | "b", z: Zone) => {
    const xs = list.map((o) => o.c[e]!.p[0])
    const side = s * (v.x1 - v.x0 + Math.min(Math.abs(v.x0), Math.abs(v.x1)))
    return {
      z0: z.low,
      z1: z.high,
      x0: Math.min(side, ...xs),
      x1: Math.max(side, ...xs),
    }
  }
  const height = Math.max(za.low - zb.high, zb.low - za.high)
  return {
    list: list
      .map((o) => ({ ...o, far: far(o.c) }))
      .sort((p, q) => q.far - p.far || p.i - q.i),
    s,
    v,
    a: za,
    b: zb,
    rows: rows + 1,
    pitch,
    spans: [
      span("a", za),
      span("b", zb),
      // The side, where it goes up or down.
      {
        z0: Math.min(za.low, zb.low),
        z1: Math.max(za.high, zb.high),
        x0: v.x0,
        x1: v.x1,
      },
    ],
    into: height > INTO,
  }
}

const meet = (p: Bundle, q: Bundle) =>
  p.spans.some((a) =>
    q.spans.some(
      (b) =>
        a.z0 < b.z1 + 8 &&
        b.z0 < a.z1 + 8 &&
        // Two that part at one column of ports are not in each other's way.
        a.x0 < b.x1 - 4 &&
        b.x0 < a.x1 - 4
    )
  )

/** Gives each bundle its columns and each cable its corners. */
function placed(
  bundles: readonly Bundle[],
  gap: { cable: number; metal: number }
): Combed[][] {
  const taken: { b: Bundle; y0: number; y1: number }[] = []
  const out: Combed[][] = []
  for (const b of bundles) {
    const back = Math.min(b.a.back, b.b.back)
    const outer = Math.max(b.a.out, b.b.out)
    const near = taken.filter((t) => meet(t.b, b))
    // Where a cable comes out of its port and turns: no need to step aside.
    const first = b.list[0].c
    const own = Math.min(first.a.p[1], first.b!.p[1]) - first.bend
    const thickness = (y: number) => y - cellsOf(b, y, b.list.length).at(-1)!.y
    // As far back or as far out as it may, or right beside another bundle:
    // that leaves the most room for the next one.
    const edges = [back, ...near.map((t) => t.y0 - b.pitch)]
    for (const y of [outer, ...near.map((t) => t.y1 + b.pitch)])
      for (let k = 0; k < 20; k++) {
        const at = y + k * b.pitch
        if (at - thickness(at) >= y - 1e-6) {
          edges.push(at)
          break
        }
      }
    let best: { y: number; cost: number; thick: number } | null = null
    for (const y of edges) {
      const thick = thickness(y)
      if (y > back + 1e-6 || y - thick < outer - 1e-6) continue
      if (
        near.some(
          (t) => y - thick < t.y1 + b.pitch - 1e-6 && y > t.y0 - b.pitch + 1e-6
        )
      )
        continue
      const cost = Math.abs(y - thick / 2 - own)
      if (!best || cost < best.cost) best = { y, cost, thick }
    }
    if (!best) continue
    taken.push({ b, y0: best.y - best.thick, y1: best.y })
    out.push(lanes(b, best.y, gap))
  }
  return out
}

/** The first places of a bundle whose deepest column is at `deepest`. */
function cellsOf(b: Bundle, deepest: number, count: number) {
  const { rows, pitch } = b
  const down = b.a.low > b.b.low
  const out: { y: number; za: number; zb: number; turn: number }[] = []
  for (let n = 0; out.length < count && n < 40 * rows; n++) {
    const q = n % rows
    const y = deepest - Math.floor(n / rows) * pitch
    // The first lie furthest from where the others come in.
    const ra = b.a.above ? q : rows - 1 - q
    const turn = down ? ra : rows - 1 - ra
    const rb = down ? rows - 1 - turn : turn
    const za = (b.a.low + b.a.high - (rows - 1) * pitch) / 2 + ra * pitch
    const zb = (b.b.low + b.b.high - (rows - 1) * pitch) / 2 + rb * pitch
    if (b.a.holds && !b.a.holds(y, za)) continue
    if (b.b.holds && !b.b.holds(y, zb)) continue
    out.push({ y, za, zb, turn })
  }
  return out
}

function lanes(
  b: Bundle,
  deepest: number,
  gap: { cable: number; metal: number }
): Combed[] {
  const { s, v, rows, pitch } = b
  const need = pitch / 2 + gap.metal
  const inner = Math.min(Math.abs(v.x0), Math.abs(v.x1)) + v.wall + need
  const way = b.a.low > b.b.low ? -1 : 1
  const cells = cellsOf(b, deepest, b.list.length)
  return b.list.map(({ c, i }, n) => {
    const { y, za, zb, turn } = cells[n]
    // The long ones turn outside the short ones, so both pass.
    const x = s * (inner + (turn + (b.into ? rows : 0)) * pitch)
    const side: P3[] = [[x, y, za]]
    if (b.into) {
      const shift = v.y0 + v.wall + need - b.a.out
      // The deepest turns back first: they stay as far apart as they were.
      const lag = (deepest - y) * STAGGER
      const from = c.bend * (1 + STAGGER) + 2 + lag
      side.push(
        [x, y, za + way * from],
        [x, y + shift, za + way * (from + shift)],
        [x, y + shift, zb - way * (from + shift)],
        [x, y, zb - way * from]
      )
    }
    side.push([x, y, zb])
    // Without going back into the vertical way: these are the short ones.
    const others: P3[][] = []
    const front = b.a.out > b.b.out ? b.a.out : b.b.out
    for (let d = y; d >= front - 1e-6; d -= pitch)
      for (let t = rows; t < rows + 3; t++) {
        const at = s * (inner + t * pitch)
        others.push([
          [at, d, za],
          [at, d, zb],
        ])
      }
    return { i, side, others }
  })
}
