import type { HeldBundle } from "@/components/floorplan/tray-lanes"
import { placeLane } from "@/components/floorplan/tray-lanes"
import type { Section } from "@/components/cable-lay/places"

/**
 * The cables in a horizontal cable manager while they are arranged
 * (`/api/rack-pathways/<id>/cables/`). Pure: the editor draws what this
 * answers. Only what somebody chose is in the draft; the rest is automatic.
 */

export type WayOut = "left" | "rear" | "right"
export type End = "A" | "B"

type Chosen = Partial<Record<End, string>>

export interface ManagerOpening {
  name: string
  label: string
  side: "top" | "bottom"
  /** Its middle, right of the manager's, seen from its face. */
  x_mm: number
  width_mm: number
  depth_mm: number
  usable_mm2: number
}

export interface ManagerCable {
  /** `hidden-<n>` for one the reader may not view. */
  id: string
  hidden: boolean
  label: string
  color: string
  type: string
  diameter_mm: number
  from: string
  to: string
  ends: {
    end: End
    side: "top" | "bottom"
    opening: string | null
    auto_opening: string | null
    port: string
    device: string
  }[]
  /** Blank: it stays in the manager. */
  way_out: WayOut | ""
  way_out_by_hand: boolean
  auto_way_out: WayOut | ""
  /** Its route was set by hand, and that says where it leaves. */
  route_by_hand: boolean
  /** Cables of one device here: they make up a bundle by themselves. */
  group: number
}

export interface ManagerBundle {
  id: string
  name: string
  way_out: WayOut
  cables: string[]
}

export interface ManagerCables {
  id: string
  key: string
  label: string
  rack: { id: string; name: string }
  version: string
  fill_limit_pct: number
  openings: ManagerOpening[]
  ways_out: {
    way_out: WayOut
    label: string
    width_mm: number
    height_mm: number
    usable_mm2: number
  }[]
  cables: ManagerCable[]
  bundles: ManagerBundle[]
}

export interface ManagerDraft {
  openings: Partial<Record<string, Chosen>>
  waysOut: Partial<Record<string, WayOut>>
  bundles: ManagerBundle[]
}

/** The width of a panel: the openings stand in it (mm). */
export const PANEL_MM = 482.6

/** A cable is drawn where it goes in and again where it leaves, so a place
 * in the drawing is a cable and its end, or its way out. */
export const spotOf = (cable: string, at: End | "out") => `${cable} ${at}`
export const cableOf = (spot: string) => spot.slice(0, spot.lastIndexOf(" "))
const endOf = (spot: string) => spot.slice(spot.lastIndexOf(" ") + 1)

export function draftOf(m: ManagerCables): ManagerDraft {
  const openings: ManagerDraft["openings"] = {}
  const waysOut: ManagerDraft["waysOut"] = {}
  for (const c of m.cables) {
    for (const e of c.ends)
      if (e.opening) openings[c.id] = { ...openings[c.id], [e.end]: e.opening }
    if (c.way_out_by_hand && c.way_out) waysOut[c.id] = c.way_out
  }
  return { openings, waysOut, bundles: m.bundles }
}

export const wayOutOf = (c: ManagerCable, d: ManagerDraft): WayOut | "" =>
  d.waysOut[c.id] ?? c.auto_way_out

export const openingOf = (
  c: ManagerCable,
  end: ManagerCable["ends"][number],
  d: ManagerDraft
): string | null => d.openings[c.id]?.[end.end] ?? end.auto_opening

/** The bundles of a way out: the ones somebody made, then one for each
 * device the other cables come from. */
export function bundlesOf(
  m: ManagerCables,
  d: ManagerDraft,
  out: WayOut
): HeldBundle[] {
  const here = m.cables.filter((c) => wayOutOf(c, d) === out)
  const ids = new Set(here.map((c) => c.id))
  const made = d.bundles
    .filter((b) => b.way_out === out)
    .map((b) => ({
      id: b.id,
      name: b.name,
      cables: b.cables.filter((c) => ids.has(c)),
    }))
    .filter((b) => b.name || b.cables.length)
  const taken = new Set(made.flatMap((b) => b.cables))
  const groups = new Map<number, string[]>()
  for (const c of here)
    if (!taken.has(c.id))
      groups.set(c.group, [...(groups.get(c.group) ?? []), c.id])
  const alone = [...groups.values()].map((cables) => ({
    id: null,
    name: "",
    cables,
  }))
  return [...made, ...alone].map((b, i) => ({ ...b, number: i + 1 }))
}

const share = (cables: readonly { r: number }[], usable: number) =>
  (100 * cables.reduce((a, c) => a + Math.PI * c.r * c.r, 0)) / usable

/** The openings of one side with the cables that go in there, from above. */
export function openingSections(
  m: ManagerCables,
  d: ManagerDraft,
  side: "top" | "bottom"
): Section[] {
  const inside = new Map<string, [string, number][]>()
  for (const c of m.cables)
    for (const e of c.ends) {
      const at = openingOf(c, e, d)
      if (e.side !== side || !at) continue
      const row = inside.get(at) ?? []
      row.push([spotOf(c.id, e.end), c.diameter_mm])
      inside.set(at, row)
    }
  return m.openings
    .filter((o) => o.side === side)
    .map((o) => {
      const x = PANEL_MM / 2 + o.x_mm - o.width_mm / 2
      const { cables } = placeLane(o.width_mm, "side", [
        inside.get(o.name) ?? [],
      ])
      const full = share(cables, o.usable_mm2)
      return {
        id: o.name,
        name: o.label,
        x,
        width: o.width_mm,
        full,
        tooFull: full > 100,
        bundled: false,
        divider: false,
        cables: cables.map((c) => ({ ...c, x: x + c.x })),
        rings: [],
      }
    })
}

/** The ways out side by side, with their bundles. */
export function outSections(m: ManagerCables, d: ManagerDraft): Section[] {
  const size = new Map(m.cables.map((c) => [c.id, c.diameter_mm]))
  let x = 0
  return m.ways_out.map((o) => {
    const bundles = bundlesOf(m, d, o.way_out)
    const { cables, rings } = placeLane(
      o.width_mm,
      "round",
      bundles.map((b) =>
        b.cables.map((c) => [spotOf(c, "out"), size.get(c) ?? 0] as const)
      )
    )
    const full = share(cables, o.usable_mm2)
    const left = x
    x += o.width_mm
    return {
      id: o.way_out,
      name: o.label,
      x: left,
      width: o.width_mm,
      full,
      tooFull: full > 100,
      bundled: true,
      divider: true,
      cables: cables.map((c) => ({ ...c, x: left + c.x })),
      rings: rings.map(({ group, ...r }) => ({
        ...r,
        x: left + r.x,
        number: bundles[group].number,
        id: bundles[group].id,
        name: bundles[group].name,
      })),
    }
  })
}

/** Cables somebody put where they are, by their place. */
export function byHand(m: ManagerCables, d: ManagerDraft): Set<string> {
  const out = new Set<string>()
  for (const [id, ends] of Object.entries(d.openings))
    for (const end of Object.keys(ends ?? {})) out.add(spotOf(id, end as End))
  const bundled = new Set(d.bundles.flatMap((b) => b.cables))
  for (const c of m.cables)
    if (d.waysOut[c.id] || bundled.has(c.id)) out.add(spotOf(c.id, "out"))
  return out
}

/** Lead cables through an opening; null: the one nearest to their port. */
export function toOpening(
  m: ManagerCables,
  d: ManagerDraft,
  spots: readonly string[],
  opening: string | null
): ManagerDraft {
  const side = m.openings.find((o) => o.name === opening)?.side
  const openings = { ...d.openings }
  let changed = false
  for (const spot of spots) {
    const c = m.cables.find((x) => x.id === cableOf(spot))
    const end = c?.ends.find((e) => e.end === endOf(spot))
    if (!c || c.hidden || !end || (opening && end.side !== side)) continue
    if (opening && openingOf(c, end, d) === opening) continue
    if (!opening && !d.openings[c.id]?.[end.end]) continue
    const { [end.end]: _was, ...rest } = openings[c.id] ?? {}
    if (opening && opening !== end.auto_opening)
      openings[c.id] = { ...rest, [end.end]: opening }
    else if (Object.keys(rest).length) openings[c.id] = rest
    else delete openings[c.id]
    changed = true
  }
  return changed ? { ...d, openings } : d
}

const tidy = (d: ManagerDraft): ManagerDraft => ({
  ...d,
  bundles: d.bundles.filter((b) => b.name || b.cables.length),
})

/** The draft with the bundle of this number as one of its own, and its id. */
function own(
  m: ManagerCables,
  d: ManagerDraft,
  out: WayOut,
  number: number
): [ManagerDraft, string] | null {
  const b = bundlesOf(m, d, out).find((x) => x.number === number)
  if (!b) return null
  if (b.id) return [d, b.id]
  const made: ManagerBundle = {
    id: crypto.randomUUID(),
    name: "",
    way_out: out,
    cables: b.cables,
  }
  return [{ ...d, bundles: [...d.bundles, made] }, made.id]
}

/** Who of these may leave another way: not one whose route was set by hand,
 * nor one the reader may not view. */
export const canLeave = (m: ManagerCables, d: ManagerDraft, out: WayOut) => {
  const by = new Map(m.cables.map((c) => [c.id, c]))
  return (id: string) => {
    const c = by.get(id)
    return !!c && !c.hidden && (!c.route_by_hand || wayOutOf(c, d) === out)
  }
}

/** Lead cables out another way, into its bundle of that number or a new
 * one. */
export function toWayOut(
  m: ManagerCables,
  d: ManagerDraft,
  ids: readonly string[],
  out: WayOut,
  bundle: number | "new"
): ManagerDraft {
  const some = ids.filter(canLeave(m, d, out))
  if (!some.length) return d
  let next = d
  let into = crypto.randomUUID() as string
  if (bundle === "new")
    next = {
      ...d,
      bundles: [...d.bundles, { id: into, name: "", way_out: out, cables: [] }],
    }
  else {
    const made = own(m, d, out, bundle)
    if (!made) return d
    ;[next, into] = made
  }
  const mine = new Set(some)
  const waysOut = { ...d.waysOut }
  for (const id of some) {
    const c = m.cables.find((x) => x.id === id)
    if (!c || wayOutOf(c, d) === out) continue
    if (c.auto_way_out === out) delete waysOut[id]
    else waysOut[id] = out
  }
  return tidy({
    ...next,
    waysOut,
    bundles: next.bundles.map((b) => {
      const rest = b.cables.filter((c) => !mine.has(c))
      return { ...b, cables: b.id === into ? [...rest, ...some] : rest }
    }),
  })
}

/** Back to where they leave by themselves, in no bundle of their own. */
export function toAutomatic(
  m: ManagerCables,
  d: ManagerDraft,
  ids: readonly string[]
): ManagerDraft {
  const mine = new Set(
    ids.filter((id) => m.cables.some((c) => c.id === id && !c.hidden))
  )
  if (!mine.size) return d
  return tidy({
    ...d,
    waysOut: Object.fromEntries(
      Object.entries(d.waysOut).filter(([id]) => !mine.has(id))
    ),
    bundles: d.bundles.map((b) => ({
      ...b,
      cables: b.cables.filter((c) => !mine.has(c)),
    })),
  })
}

/** Move a whole bundle: before another of its way out (`before` null: last),
 * or to another way out. */
export function moveBundle(
  m: ManagerCables,
  d: ManagerDraft,
  from: WayOut,
  number: number,
  to: WayOut,
  before: number | null
): ManagerDraft {
  const b = bundlesOf(m, d, from).find((x) => x.number === number)
  if (!b) return d
  if (from !== to) {
    const next = toWayOut(m, d, b.cables, to, "new")
    if (next === d || !b.name) return next
    // Its name goes with it.
    const last = next.bundles.length - 1
    return tidy({
      ...next,
      bundles: next.bundles
        .map((x, i) => (i === last ? { ...x, name: b.name } : x))
        .filter((x) => x.id !== b.id || x.cables.length),
    })
  }
  // All of them get an order of their own.
  let next = d
  for (const x of bundlesOf(m, d, from))
    if (!x.id) next = own(m, next, from, x.number)?.[0] ?? next
  const rows = bundlesOf(m, next, from)
  const moved = rows[number - 1]
  const rest = rows.filter((x) => x !== moved)
  const at = before === null ? -1 : rest.indexOf(rows[before - 1])
  rest.splice(at < 0 ? rest.length : at, 0, moved)
  const order = new Map(rest.map((x, i) => [x.id, i]))
  const mine = next.bundles
    .filter((x) => order.has(x.id))
    .sort((p, q) => (order.get(p.id) ?? 0) - (order.get(q.id) ?? 0))
  return {
    ...next,
    bundles: [...next.bundles.filter((x) => !order.has(x.id)), ...mine],
  }
}

export function nameBundle(
  m: ManagerCables,
  d: ManagerDraft,
  out: WayOut,
  number: number,
  name: string
): ManagerDraft {
  const made = own(m, d, out, number)
  if (!made) return d
  const [next, id] = made
  return tidy({
    ...next,
    bundles: next.bundles.map((b) => (b.id === id ? { ...b, name } : b)),
  })
}

/** What Save sends. */
export const payload = (m: ManagerCables, d: ManagerDraft) => ({
  version: m.version,
  openings: d.openings,
  ways_out: d.waysOut,
  bundles: d.bundles,
})
