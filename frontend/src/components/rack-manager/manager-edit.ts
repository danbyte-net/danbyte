import type { HeldBundle } from "@/components/floorplan/tray-lanes"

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
    /** Right of the manager's middle, seen from its face; null: unknown. */
    x_mm: number | null
    /** It goes through the manager at this end. */
    through: boolean
    /** On the other face of the rack. */
    behind: boolean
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
  u_height: number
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
  /** `in`: between its two ports, inside the manager. */
  waysOut: Partial<Record<string, WayOut | "in">>
  bundles: ManagerBundle[]
}

/** The width of a panel: the openings stand in it (mm). */
export const PANEL_MM = 482.6

export function draftOf(m: ManagerCables): ManagerDraft {
  const openings: ManagerDraft["openings"] = {}
  const waysOut: ManagerDraft["waysOut"] = {}
  for (const c of m.cables) {
    for (const e of c.ends)
      if (e.opening) openings[c.id] = { ...openings[c.id], [e.end]: e.opening }
    if (c.way_out_by_hand) waysOut[c.id] = c.way_out || "in"
  }
  return { openings, waysOut, bundles: m.bundles }
}

export const wayOutOf = (c: ManagerCable, d: ManagerDraft): WayOut | "" => {
  const out = d.waysOut[c.id] ?? c.auto_way_out
  return out === "in" ? "" : out
}

/** The ends that go through the manager: both, or the first of one that
 * leaves it. */
export const endsIn = (c: ManagerCable, d: ManagerDraft) =>
  wayOutOf(c, d) === ""
    ? c.ends
    : c.ends.filter((e) => e.through && !e.behind).slice(0, 1)

/** It may run inside the manager, from one port to the other. */
const canStay = (c: ManagerCable) =>
  !c.hidden && c.ends.filter((e) => !e.behind).length === 2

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

/** How full each opening and way out is, in percent. */
export function fullOf(m: ManagerCables, d: ManagerDraft): Map<string, number> {
  const room = new Map<string, number>([
    ...m.openings.map((o) => [o.name, o.usable_mm2] as const),
    ...m.ways_out.map((o) => [o.way_out, o.usable_mm2] as const),
  ])
  const full = new Map<string, number>()
  const add = (at: string | null, mm: number) => {
    const usable = at && room.get(at)
    if (!usable) return
    const area = (Math.PI * mm * mm) / 4
    full.set(at, (full.get(at) ?? 0) + (100 * area) / usable)
  }
  for (const c of m.cables) {
    for (const e of endsIn(c, d)) add(openingOf(c, e, d), c.diameter_mm)
    add(wayOutOf(c, d), c.diameter_mm)
  }
  return full
}

/** Cables somebody chose something for. */
export function byHand(d: ManagerDraft): Set<string> {
  return new Set([
    ...Object.keys(d.openings),
    ...Object.keys(d.waysOut),
    ...d.bundles.flatMap((b) => b.cables),
  ])
}

/** Lead a whole bundle out another way, with its name. */
export function moveBundle(
  m: ManagerCables,
  d: ManagerDraft,
  from: WayOut,
  number: number,
  to: WayOut
): ManagerDraft {
  const b = bundlesOf(m, d, from).find((x) => x.number === number)
  if (!b || from === to) return d
  const ids = b.cables.filter(canLeave(m, d, to))
  if (!ids.length) return d
  const next = toWayOut(m, d, ids, to, null)
  const made = d.bundles.find((x) => x.id === b.id)
  if (!made) return next
  // What can't come along keeps the bundle it was in.
  const all = ids.length === b.cables.length
  return {
    ...next,
    bundles: [
      ...next.bundles.filter((x) => !all || x.id !== made.id),
      {
        ...made,
        id: all ? made.id : crypto.randomUUID(),
        way_out: to,
        cables: ids,
      },
    ],
  }
}

/** Keep cables inside the manager, between their two ports. */
export function toInside(
  m: ManagerCables,
  d: ManagerDraft,
  ids: readonly string[]
): ManagerDraft {
  const some = m.cables.filter(
    (c) => ids.includes(c.id) && canStay(c) && wayOutOf(c, d) !== ""
  )
  if (!some.length) return d
  const mine = new Set(some.map((c) => c.id))
  const waysOut = { ...d.waysOut }
  for (const c of some)
    if (c.auto_way_out === "") delete waysOut[c.id]
    else waysOut[c.id] = "in"
  return tidy({
    ...d,
    waysOut,
    bundles: d.bundles.map((b) => ({
      ...b,
      cables: b.cables.filter((c) => !mine.has(c)),
    })),
  })
}

/** Lead cables to an opening they are dragged to. One that left by a side
 * and is led to the opening at its other port stays inside again. */
export function dropOnOpening(
  m: ManagerCables,
  d: ManagerDraft,
  ids: readonly string[],
  opening: string
): ManagerDraft {
  const side = m.openings.find((o) => o.name === opening)?.side
  const back = m.cables.filter(
    (c) => ids.includes(c.id) && !endsIn(c, d).some((e) => e.side === side)
  )
  return toOpening(
    m,
    toInside(
      m,
      d,
      back.map((c) => c.id)
    ),
    ids,
    opening
  )
}

/** Lead cables through an opening, the ones with a port on its side. */
export function toOpening(
  m: ManagerCables,
  d: ManagerDraft,
  ids: readonly string[],
  opening: string
): ManagerDraft {
  const side = m.openings.find((o) => o.name === opening)?.side
  const openings = { ...d.openings }
  let changed = false
  for (const c of m.cables)
    for (const e of c.ends) {
      if (!ids.includes(c.id) || c.hidden || e.side !== side) continue
      if (openingOf(c, e, d) === opening) continue
      const { [e.end]: _was, ...rest } = openings[c.id] ?? {}
      if (opening !== e.auto_opening)
        openings[c.id] = { ...rest, [e.end]: opening }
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

/** Who may leave this way: not one the reader may not view. One
 * between two ports goes out by a side and comes back to its port. */
export const canLeave = (m: ManagerCables, d: ManagerDraft, out: WayOut) => {
  const by = new Map(m.cables.map((c) => [c.id, c]))
  return (id: string) => {
    const c = by.get(id)
    if (!c || c.hidden) return false
    const now = wayOutOf(c, d)
    return now === out || now !== "" || out !== "rear"
  }
}

/** Lead cables out another way: into its bundle of that number, a new one,
 * or (null) with the other cables of their device. */
export function toWayOut(
  m: ManagerCables,
  d: ManagerDraft,
  ids: readonly string[],
  out: WayOut,
  bundle: number | "new" | null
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
  else if (bundle !== null) {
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

/** Back to what they do by themselves. */
export function toAutomatic(
  m: ManagerCables,
  d: ManagerDraft,
  ids: readonly string[]
): ManagerDraft {
  const mine = new Set(
    ids.filter((id) => m.cables.some((c) => c.id === id && !c.hidden))
  )
  const hand = byHand(d)
  if (![...mine].some((id) => hand.has(id))) return d
  const others = <T>(all: Record<string, T>) =>
    Object.fromEntries(Object.entries(all).filter(([id]) => !mine.has(id)))
  return tidy({
    openings: others(d.openings),
    waysOut: others(d.waysOut),
    bundles: d.bundles.map((b) => ({
      ...b,
      cables: b.cables.filter((c) => !mine.has(c)),
    })),
  })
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
