/**
 * The lane editor's draft of a run of cable trays, and every edit as a
 * function from one draft to the next (docs/architecture/floor-plans.md).
 * Nothing here draws or asks the server: `lane-editor.tsx` keeps the drafts,
 * for undo, and saves the last one with one PUT.
 */
import type { TrayLevel } from "@/lib/api"

import { MIN_LANE_MM, arrange, lanesOn, layTray } from "./tray-lanes"
import type {
  Held,
  HeldBundle,
  LaidLane,
  Lane,
  LaneCable,
  LaneKind,
  Placed,
  TrayLaneWidth,
} from "./tray-lanes"

/** What a tray without a recorded size is drawn as (mm). */
export const TRAY_WIDTH_MM = 200
export const TRAY_SIDE_MM = 80

export interface RunTray {
  id: string
  name: string
  points: [number, number][]
  color: string
  kind?: string
  level?: TrayLevel
  capacity?: number | null
  width_mm: number | null
  side_height_mm: number | null
  /** Drawn against the way the run is followed. */
  reversed: boolean
  /** The tray the run comes from. */
  from: string | null
  lane_set: string | null
  lanes: TrayLaneWidth[]
  cables: string[]
  /** Its version, for a plan edited beside this. */
  updated_at?: string
}

export interface RunCable extends LaneCable {
  hidden: boolean
  label: string
  color: string
  type: string
  from: string
  to: string
}

/** `GET floor-plan-trays/<id>/run/`. */
export interface TrayRun {
  tray: string
  lane_set: string | null
  lane_sets: {
    id: string
    name: string
    lanes: Lane[]
    placed: Placed[]
    tray_count: number
  }[]
  trays: RunTray[]
  hidden_tray_count: number
  cables: RunCable[]
  version: string
}

/** What an edit applies to. */
export type Scope = "run" | "onward" | "tray"

export interface DraftTray {
  /** The lanes it has, where that is not simply the run's. */
  lanes: TrayLaneWidth[]
  width_mm: number | null
  side_height_mm: number | null
}

export interface LaneDraft {
  lanes: Lane[]
  /** The trays that share these lanes. */
  trays: Record<string, DraftTray>
  placed: Placed[]
}

/** Where an edit is made: the tray in view, and how far it goes. */
export interface At {
  run: TrayRun
  tray: string
  scope: Scope
}

/** A tray without lanes is one, with everything in it. */
const WHOLE: Lane = {
  id: "",
  name: "All cables",
  width_mm: null,
  takes: ["others"],
  lay: "side",
  bundle_size: 24,
  bundles: [],
}

const own = (t: RunTray, lanes: TrayLaneWidth[]): DraftTray => ({
  lanes,
  width_mm: t.width_mm,
  side_height_mm: t.side_height_mm,
})

/** The lanes the tray in view belongs to: its own, else the run's only ones. */
function setOf(run: TrayRun) {
  return (
    run.lane_sets.find((s) => s.id === run.lane_set) ??
    (run.lane_sets.length === 1 ? run.lane_sets[0] : undefined)
  )
}

export function draftOf(run: TrayRun): LaneDraft {
  const set = setOf(run)
  // Trays with other lanes keep them until somebody says otherwise.
  const mine = run.trays.filter(
    (t) => !t.lane_set || t.lane_set === set?.id || t.id === run.tray
  )
  return {
    lanes: set?.lanes ?? [],
    placed: set?.placed ?? [],
    trays: Object.fromEntries(
      mine.map((t) => [t.id, own(t, t.lane_set === set?.id ? t.lanes : [])])
    ),
  }
}

/** The run's trays that have other lanes. */
export const othersOf = (run: TrayRun, d: LaneDraft): RunTray[] =>
  run.trays.filter((t) => !(t.id in d.trays))

/** One set of lanes for the whole run. */
export const joinAll = (run: TrayRun, d: LaneDraft): LaneDraft => ({
  ...d,
  trays: {
    ...Object.fromEntries(run.trays.map((t) => [t.id, own(t, [])])),
    ...d.trays,
  },
})

/** The trays an edit reaches: all, those from the one in view on away from
 * the start of the run, or it alone. */
export function reach({ run, tray, scope }: At, d: LaneDraft): string[] {
  if (scope === "tray") return [tray]
  if (scope === "run") return Object.keys(d.trays)
  const from = new Map(run.trays.map((t) => [t.id, t.from]))
  const on = (id: string) => {
    let at: string | null | undefined = id
    for (let n = 0; at && n <= from.size; n++) {
      if (at === tray) return true
      at = from.get(at)
    }
    return false
  }
  return Object.keys(d.trays).filter(on)
}

export const sizeOf = (t: DraftTray): [number, number] => [
  t.width_mm || TRAY_WIDTH_MM,
  t.side_height_mm || TRAY_SIDE_MM,
]

/** The lanes one tray shows. */
export const lanesAt = (d: LaneDraft, tray: string): Lane[] =>
  d.lanes.length ? lanesOn(d.lanes, d.trays[tray].lanes) : [WHOLE]

/** Who lies in which lane and bundle, on every tray of the draft. */
export const heldOf = (run: TrayRun, d: LaneDraft): Held =>
  arrange(
    d.lanes.length ? d.lanes : [WHOLE],
    run.trays
      .filter((t) => t.id in d.trays)
      .map((t) => ({ id: t.id, cables: t.cables, lanes: d.trays[t.id].lanes })),
    run.cables,
    d.placed
  )

export function layoutOf(
  d: LaneDraft,
  held: Held,
  cables: ReadonlyMap<string, LaneCable>,
  tray: string
): LaidLane[] {
  const [width, side] = sizeOf(d.trays[tray])
  return layTray(width, side, lanesAt(d, tray), held[tray] ?? {}, cables)
}

// ── widths ───────────────────────────────────────────────────────────────

type Widths = Record<string, number>
const round = (n: number) => Math.round(n * 10) / 10
const widthsOf = (laid: readonly LaidLane[]): Widths =>
  Object.fromEntries(laid.map((l) => [l.lane, round(l.width)]))

/** Write the widths the tray in view shows, as far as the edit goes. */
function setWidths(d: LaneDraft, at: At, widths: Widths): LaneDraft {
  const listed = (t: DraftTray): TrayLaneWidth[] =>
    lanesOn(d.lanes, t.lanes).map((l) => ({
      id: l.id,
      width_mm: widths[l.id] ?? l.width_mm,
    }))
  const trays = { ...d.trays }
  if (at.scope === "run") {
    const mine = trays[at.tray]
    // It shows what the run has from here on, unless it has other lanes.
    const every = d.lanes.filter((l) => !l.optional).map((l) => l.id)
    const same =
      Object.keys(widths).length === every.length &&
      every.every((id) => id in widths)
    if (mine.lanes.length)
      trays[at.tray] = { ...mine, lanes: same ? [] : listed(mine) }
    return {
      ...d,
      trays,
      lanes: d.lanes.map((l) =>
        l.id in widths ? { ...l, width_mm: widths[l.id] } : l
      ),
    }
  }
  for (const id of reach(at, d))
    trays[id] = { ...trays[id], lanes: listed(trays[id]) }
  return { ...d, trays }
}

/** Move the border left of lane `i`, so that the one before it is `want`
 * wide. */
export function moveBorder(
  d: LaneDraft,
  at: At,
  laid: readonly LaidLane[],
  i: number,
  want: number
): LaneDraft {
  const w = widthsOf(laid)
  const [a, b] = [laid[i - 1].lane, laid[i].lane]
  const both = w[a] + w[b]
  const least = Math.min(MIN_LANE_MM, both / 2)
  w[a] = round(Math.max(least, Math.min(both - least, want)))
  w[b] = round(both - w[a])
  return setWidths(d, at, w)
}

/** A width typed in: the lane after it gives way, for the last the one
 * before. */
export function setWidth(
  d: LaneDraft,
  at: At,
  laid: readonly LaidLane[],
  lane: string,
  want: number
): LaneDraft {
  const i = laid.findIndex((l) => l.lane === lane)
  if (i < 0 || laid.length < 2) return d
  if (i < laid.length - 1) return moveBorder(d, at, laid, i + 1, want)
  const both = laid[i - 1].width + laid[i].width
  return moveBorder(d, at, laid, i, both - want)
}

/** A tray's own size; its lanes keep their shares. */
export function setSize(
  d: LaneDraft,
  at: At,
  field: "width_mm" | "side_height_mm",
  value: number | null
): LaneDraft {
  const trays = { ...d.trays }
  for (const id of reach(at, d)) trays[id] = { ...trays[id], [field]: value }
  return { ...d, trays }
}

// ── lanes ────────────────────────────────────────────────────────────────

/** Without the lanes no tray has. */
function prune(d: LaneDraft): LaneDraft {
  const used = new Set(
    Object.values(d.trays).flatMap((t) => t.lanes.map((l) => l.id))
  )
  const lanes = d.lanes.filter((l) => !l.optional || used.has(l.id))
  return lanes.length === d.lanes.length ? d : { ...d, lanes }
}

const freeName = (lanes: readonly Lane[]) => {
  for (let n = lanes.length + 1; ; n++)
    if (!lanes.some((l) => l.name === `Lane ${n}`)) return `Lane ${n}`
}

const newLane = (over: Partial<Lane>): Lane => ({
  id: crypto.randomUUID(),
  name: "",
  width_mm: null,
  takes: [],
  tag: null,
  lay: "side",
  bundle_size: 24,
  divider: false,
  optional: false,
  bundles: [],
  ...over,
})

/** Half of the widest lane as a new one, or as `back`: one the run has and
 * this tray doesn't. Null where there is no room. */
export function addLane(
  d: LaneDraft,
  at: At,
  laid: readonly LaidLane[],
  back?: string
): { draft: LaneDraft; lane: string } | null {
  const wide = laid.reduce((a, b) => (b.width > a.width ? b : a))
  if (wide.width < 2 * MIN_LANE_MM) return null
  const half = Math.round(wide.width / 10) * 5
  const w = widthsOf(laid)
  if (!d.lanes.length) {
    // The first two: what lies there now, and an empty one.
    const all = newLane({ name: "All cables", takes: ["others"] })
    const lane = newLane({ name: "Lane 2" })
    all.width_mm = round(wide.width - half)
    lane.width_mm = half
    return { draft: { ...d, lanes: [all, lane] }, lane: lane.id }
  }
  const whole = at.scope === "run" && !back
  const lane = back ?? newLane({ name: freeName(d.lanes), optional: !whole }).id
  w[wide.lane] = round(wide.width - half)
  w[lane] = half
  const after = d.lanes.findIndex((l) => l.id === wide.lane) + 1
  const lanes = back
    ? d.lanes
    : [
        ...d.lanes.slice(0, after),
        newLane({
          id: lane,
          name: freeName(d.lanes),
          divider: d.lanes.some((l) => l.divider),
          optional: !whole,
        }),
        ...d.lanes.slice(after),
      ]
  // Who has a list of its own gets the lane into it.
  const trays = { ...d.trays }
  const some = whole ? Object.keys(trays) : reach(at, d)
  for (const id of some) {
    const t = trays[id]
    if (whole && !t.lanes.length) continue
    if (t.lanes.some((l) => l.id === lane)) continue
    const has = new Set(lanesOn(d.lanes, t.lanes).map((l) => l.id)).add(lane)
    const now = new Map(
      lanesOn(d.lanes, t.lanes).map((l) => [l.id, l.width_mm])
    )
    trays[id] = {
      ...t,
      lanes: lanes
        .filter((l) => has.has(l.id))
        .map((l) => ({ id: l.id, width_mm: now.get(l.id) ?? null })),
    }
  }
  return { draft: setWidths({ ...d, lanes, trays }, at, w), lane }
}

/** Take a lane away; its neighbour gets the room, and on the whole run what
 * it takes. Null for the last lane of a tray. */
export function removeLane(
  d: LaneDraft,
  at: At,
  lane: string
): { draft: LaneDraft; next: string } | null {
  const here = lanesAt(d, at.tray)
  const i = here.findIndex((l) => l.id === lane)
  if (i < 0 || here.length < 2) return null
  const next = here[i ? i - 1 : 1].id
  /** A list without it, and its width given to the lane beside it. */
  const without = <T extends { id: string; width_mm: number | null }>(
    list: readonly T[]
  ): T[] => {
    const n = list.findIndex((l) => l.id === lane)
    if (n < 0) return [...list]
    const to = list[n ? n - 1 : 1] as T | undefined
    return list
      .filter((l) => l.id !== lane)
      .map((l) =>
        l.id === to?.id && l.width_mm && list[n].width_mm
          ? { ...l, width_mm: round(l.width_mm + list[n].width_mm) }
          : l
      )
  }
  const trays = { ...d.trays }
  if (at.scope === "run") {
    const gone = d.lanes.find((l) => l.id === lane) as Lane
    for (const [id, t] of Object.entries(trays))
      if (t.lanes.length) trays[id] = { ...t, lanes: without(t.lanes) }
    const lanes = without(d.lanes).map((l) =>
      l.id === next ? { ...l, takes: [...l.takes, ...gone.takes] } : l
    )
    return {
      draft: prune({
        trays,
        lanes,
        placed: d.placed.filter((p) => p.lane !== lane),
      }),
      next,
    }
  }
  for (const id of reach(at, d)) {
    const t = trays[id]
    const list = lanesOn(d.lanes, t.lanes)
    if (list.length < 2 || !list.some((l) => l.id === lane)) continue
    trays[id] = {
      ...t,
      lanes: without(list).map((l) => ({ id: l.id, width_mm: l.width_mm })),
    }
  }
  return { draft: prune({ ...d, trays }), next }
}

/** Name, how it lies, tag and bundle size are the same on the whole run. */
export const patchLane = (
  d: LaneDraft,
  lane: string,
  patch: Partial<Pick<Lane, "name" | "lay" | "tag" | "bundle_size">>
): LaneDraft => ({
  ...d,
  lanes: d.lanes.map((l) => (l.id === lane ? { ...l, ...patch } : l)),
})

export const setDividers = (d: LaneDraft, divider: boolean): LaneDraft => ({
  ...d,
  lanes: d.lanes.map((l) => ({ ...l, divider })),
})

/** One lane takes a kind; another that did lets go of it. */
export const setTakes = (
  d: LaneDraft,
  lane: string,
  kind: LaneKind,
  on: boolean
): LaneDraft => ({
  ...d,
  lanes: d.lanes.map((l) => {
    const rest = l.takes.filter((k) => k !== kind)
    return { ...l, takes: on && l.id === lane ? [...rest, kind] : rest }
  }),
})

/** The run's lanes again, on trays that had others. */
export const sameAsRun = (d: LaneDraft, trays: string[]): LaneDraft =>
  prune({
    ...d,
    trays: Object.fromEntries(
      Object.entries(d.trays).map(([id, t]) => [
        id,
        trays.includes(id) ? { ...t, lanes: [] } : t,
      ])
    ),
  })

export type Preset = "data" | "fiber" | "none"

const PRESETS: Record<Preset, [Partial<Lane>, number][]> = {
  none: [],
  data: [
    [{ name: "Power", takes: ["power"] }, 0.3],
    [{ name: "Data", takes: ["others"], lay: "round" }, 0.7],
  ],
  fiber: [
    [{ name: "Power", takes: ["power"] }, 0.28],
    [{ name: "Copper", takes: ["copper", "others"], lay: "round" }, 0.5],
    [{ name: "Fiber", takes: ["fiber"], lay: "loose" }, 0.22],
  ],
}

/** New lanes for every tray of the draft, instead of what it has. */
function startWith(d: LaneDraft, lanes: Lane[]): LaneDraft {
  return {
    lanes,
    placed: [],
    trays: Object.fromEntries(
      Object.entries(d.trays).map(([id, t]) => [id, { ...t, lanes: [] }])
    ),
  }
}

export function startFrom(d: LaneDraft, tray: string, kind: Preset): LaneDraft {
  const [width] = sizeOf(d.trays[tray])
  return startWith(
    d,
    PRESETS[kind].map(([over, share]) =>
      newLane({ ...over, width_mm: Math.round((width * share) / 5) * 5 })
    )
  )
}

/** The lanes of another run, without its cables. */
export const copyLanes = (d: LaneDraft, lanes: readonly Lane[]): LaneDraft =>
  startWith(
    d,
    lanes
      .filter((l) => !l.optional)
      .map((l) => newLane({ ...l, id: crypto.randomUUID(), bundles: [] }))
  )

// ── cables by hand ───────────────────────────────────────────────────────

/** The bundles of a lane as the whole run counts them, by number. */
export function bundlesOf(held: Held, lane: string): HeldBundle[] {
  const out = new Map<number, HeldBundle>()
  for (const rows of Object.values(held))
    for (const b of rows[lane] ?? []) {
      const has = out.get(b.number)
      if (!has) out.set(b.number, { ...b, cables: [...b.cables] })
      else has.cables.push(...b.cables.filter((c) => !has.cables.includes(c)))
    }
  return [...out.values()].sort((a, b) => a.number - b.number)
}

/** The lane with its bundles up to `count` kept, so each keeps its number. */
function kept(lane: Lane, count: number): Lane {
  const bundles = [...lane.bundles]
  while (bundles.length < count)
    bundles.push({ id: crypto.randomUUID(), name: "", fill: true })
  return { ...lane, bundles }
}

const countOf = (lane: Lane, held: Held) =>
  Math.max(
    lane.bundles.length,
    ...bundlesOf(held, lane.id).map((b) => b.number)
  )

/** Put cables in a lane by hand, in its bundle of that number or a new one;
 * `lane` null: back to where they go by themselves. */
export function place(
  d: LaneDraft,
  at: At,
  held: Held,
  cables: readonly string[],
  lane: string | null,
  bundle: number | "new" | null = null
): LaneDraft {
  const hidden = new Set(at.run.cables.filter((c) => c.hidden).map((c) => c.id))
  const ids = [...new Set(cables)].filter((c) => !hidden.has(c))
  if (!ids.length) return d
  let lanes = d.lanes
  let into: string | null = null
  const to = lanes.find((l) => l.id === lane)
  if (to && to.lay === "round" && bundle !== null) {
    const count = countOf(to, held)
    const next = kept(to, bundle === "new" ? count : bundle)
    if (bundle === "new")
      next.bundles.push({ id: crypto.randomUUID(), name: "", fill: false })
    into =
      next.bundles[bundle === "new" ? next.bundles.length - 1 : bundle - 1].id
    lanes = lanes.map((l) => (l === to ? next : l))
  }
  const some = reach(at, d)
  const mine = new Set(ids)
  const put = (tray: string | null): Placed[] =>
    ids.map((cable) => ({ cable, tray, lane, bundle: into }))
  let placed: Placed[]
  if (some.length === Object.keys(d.trays).length)
    placed = [
      ...d.placed.filter((p) => !mine.has(p.cable)),
      ...(lane ? put(null) : []),
    ]
  else {
    placed = d.placed.filter(
      (p) => !(mine.has(p.cable) && p.tray && some.includes(p.tray))
    )
    const whole = new Set(placed.filter((p) => !p.tray).map((p) => p.cable))
    placed.push(
      ...some.flatMap((t) => put(t).filter((p) => lane || whole.has(p.cable)))
    )
  }
  return tidy({ ...d, lanes, placed })
}

/** Without bundles that nobody named or put a cable in. */
function tidy(d: LaneDraft): LaneDraft {
  const held = new Set(d.placed.map((p) => p.bundle))
  return {
    ...d,
    lanes: d.lanes.map((l) => {
      const keep: Lane["bundles"] = []
      for (const b of [...l.bundles].reverse())
        if (b.name || held.has(b.id) || (b.fill && keep.length)) keep.push(b)
      return keep.length === l.bundles.length
        ? l
        : { ...l, bundles: keep.reverse() }
    }),
  }
}

export function nameBundle(
  d: LaneDraft,
  held: Held,
  lane: string,
  number: number,
  name: string
): LaneDraft {
  const to = d.lanes.find((l) => l.id === lane)
  if (!to || number > countOf(to, held)) return d
  const next = kept(to, number)
  next.bundles[number - 1] = { ...next.bundles[number - 1], name }
  return tidy({ ...d, lanes: d.lanes.map((l) => (l === to ? next : l)) })
}

/** Move a whole bundle along the run: in its lane to stand before another
 * (`before` null: last), or into another lane. */
export function moveBundle(
  d: LaneDraft,
  at: At,
  held: Held,
  from: string,
  number: number,
  to: string,
  before: number | null
): LaneDraft {
  const all: At = { ...at, scope: "run" }
  const bundle = bundlesOf(held, from).find((b) => b.number === number)
  if (!bundle || (from === to && before === number)) return d
  if (from !== to) {
    const out = place(d, all, held, bundle.cables, to, "new")
    if (!bundle.name) return out
    // A name goes with it.
    const lanes = out.lanes.map((l) => {
      if (l.id === from)
        return {
          ...l,
          bundles: l.bundles.filter((b) => b.id !== bundle.id),
        }
      if (l.id !== to || l.lay !== "round") return l
      const last = l.bundles.length - 1
      return {
        ...l,
        bundles: l.bundles.map((b, i) =>
          i === last ? { ...b, name: bundle.name } : b
        ),
      }
    })
    return tidy({ ...out, lanes })
  }
  // Its cables stay together from here on; the others are filled as before.
  const put = place(d, all, held, bundle.cables, from, number)
  const lanes = put.lanes.map((l) => {
    if (l.id !== from) return l
    const bundles = [...kept(l, countOf(l, held)).bundles]
    const id = put.placed.find(
      (p) => p.lane === from && p.bundle && bundle.cables.includes(p.cable)
    )?.bundle
    const [moved] = bundles.splice(
      bundles.findIndex((b) => b.id === id),
      1
    )
    const where =
      before === null ? bundles.length : before - (before > number ? 2 : 1)
    bundles.splice(Math.max(0, where), 0, { ...moved, fill: false })
    return { ...l, bundles }
  })
  return tidy({ ...put, lanes })
}

/** Cables somebody put where they are on this tray. */
export function byHand(d: LaneDraft, tray: string): Set<string> {
  const on = new Set(lanesAt(d, tray).map((l) => l.id))
  const here = new Map<string, Placed>()
  for (const p of d.placed)
    if (p.tray === tray || (!p.tray && !here.has(p.cable))) here.set(p.cable, p)
  return new Set(
    [...here.values()]
      .filter((p) => p.lane && on.has(p.lane))
      .map((p) => p.cable)
  )
}

/** The trays that look different in `now` than in `was`: other lanes, sizes
 * or cables in them. */
export function changedTrays(
  run: TrayRun,
  was: LaneDraft,
  now: LaneDraft
): string[] {
  const look = (d: LaneDraft) => {
    const held = heldOf(run, d)
    return (id: string) =>
      id in d.trays
        ? JSON.stringify([
            d.lanes.length > 0,
            lanesAt(d, id),
            d.trays[id].width_mm,
            d.trays[id].side_height_mm,
            held[id],
          ])
        : ""
  }
  const [a, b] = [look(was), look(now)]
  return Object.keys(now.trays).filter((id) => a(id) !== b(id))
}

/** Trays whose cables pile up over the side. */
export function tooFull(
  d: LaneDraft,
  held: Held,
  cables: ReadonlyMap<string, LaneCable>
): Set<string> {
  return new Set(
    Object.keys(d.trays).filter((id) =>
      layoutOf(d, held, cables, id).some((l) => l.tooFull)
    )
  )
}

/** The body of the one PUT. */
export function payload(run: TrayRun, d: LaneDraft) {
  const known = new Set(run.cables.filter((c) => !c.hidden).map((c) => c.id))
  return {
    version: run.version,
    ...(setOf(run) ? { lane_set: setOf(run)?.id } : {}),
    lanes: d.lanes,
    placed: d.placed.filter((p) => known.has(p.cable)),
    trays: Object.entries(d.trays).map(([id, t]) => ({ id, ...t })),
  }
}
