import type { QueryClient } from "@tanstack/react-query"

import type {
  Device,
  DinRail,
  Station,
  StationLayout,
  StationMember,
} from "@/lib/api"

// PLC stations (#570): what the station page, its slot table and the device
// page share - the cached views a station write changes, the strip the
// Front view draws, and the notices where slot order and the rail disagree.

/** Every cached view a station or a member's slot shows in. */
export const STATION_VIEW_KEYS: string[][] = [
  ["stations"],
  ["station"],
  ["station-members"],
  ["stations-picker"],
  ["devices"],
  ["device"],
  // A member on a rail is drawn on its cabinet's plate, outlined by station.
  ["cabinet-devices"],
]

export function invalidateStationViews(qc: QueryClient) {
  for (const queryKey of STATION_VIEW_KEYS)
    void qc.invalidateQueries({ queryKey })
}

/** A module's width where its type does not say: a typical I/O module. */
export const DEFAULT_MODULE_MM = 35
/** The gap a missing slot number is drawn as. */
export const MISSING_SLOT_MM = 20
/** A module's height where its type does not say. */
export const DEFAULT_MODULE_HEIGHT_MM = 120
/** Margin round the strip, mm. */
export const STRIP_MARGIN_MM = 8
/** The id of the virtual rail the strip hangs on. */
export const STRIP_RAIL_ID = "station-strip"

/** One member as the Front view places it: its slot's left edge on the
 * strip, its width, and the device row (with its body) when it was loaded. */
export interface StripSlot {
  member: StationMember
  device: Device | null
  x: number
  width: number
}

export interface StationStrip {
  slots: StripSlot[]
  /** The strip's length (the virtual rail), mm. */
  length: number
  /** The tallest body, mm. */
  height: number
  /** Where the "Add module" slot starts and how wide it is, mm. */
  add: { x: number; width: number }
  /** True when drawn from the rail's real offsets, gaps and all. */
  fromRail: boolean
  rail: DinRail
}

const widthOf = (m: StationMember, d: Device | null): number =>
  d?.device_type?.width_mm ?? m.device_type?.width_mm ?? DEFAULT_MODULE_MM

const heightOf = (d: Device | null): number =>
  d?.device_type?.height_mm ?? DEFAULT_MODULE_HEIGHT_MM

/**
 * The station drawn as it hangs: one rail at true scale, each member at its
 * width in slot order. Where every member is on one rail in slot order, the
 * real offsets are kept - a gap on the rail is a gap here. Otherwise the
 * members are packed side by side, a missing slot number left as a gap.
 */
export function stationStrip(
  members: StationMember[],
  devices: Map<string, Device>,
  layout: StationLayout | null,
  addWidth = DEFAULT_MODULE_MM
): StationStrip {
  const sorted = [...members].sort((a, b) => a.slot - b.slot)
  const real =
    !!layout &&
    layout.rails === 1 &&
    layout.loose === 0 &&
    layout.order &&
    sorted.every((m) => m.din_offset_mm != null)
  const slots: StripSlot[] = []
  let at = 0
  if (real) {
    const left = Math.min(...sorted.map((m) => m.din_offset_mm ?? 0))
    for (const m of sorted) {
      const d = devices.get(m.id) ?? null
      const x = (m.din_offset_mm ?? 0) - left
      slots.push({ member: m, device: d, x, width: widthOf(m, d) })
      at = Math.max(at, x + widthOf(m, d))
    }
  } else {
    let prev: number | null = null
    for (const m of sorted) {
      if (prev != null && m.slot > prev + 1) at += MISSING_SLOT_MM
      const d = devices.get(m.id) ?? null
      slots.push({ member: m, device: d, x: at, width: widthOf(m, d) })
      at += widthOf(m, d)
      prev = m.slot
    }
  }
  const height = Math.max(
    DEFAULT_MODULE_HEIGHT_MM,
    ...slots.map((s) => heightOf(s.device))
  )
  const length = at + addWidth
  return {
    slots,
    length,
    height,
    add: { x: at, width: addWidth },
    fromRail: real,
    rail: {
      id: STRIP_RAIL_ID,
      label: "",
      profile: layout?.rail?.profile ?? "ts35",
      x_mm: STRIP_MARGIN_MM,
      y_mm: STRIP_MARGIN_MM + height / 2,
      // The rail runs under the modules only: the "Add module" slot after
      // them stays an empty dashed outline.
      length_mm: Math.max(at, 1),
    },
  }
}

/** The members' device rows put on the virtual rail at their strip
 * offsets, so the cabinet plate's renderers draw them as they hang. */
export function stripDevices(strip: StationStrip): Device[] {
  return strip.slots.flatMap((s) => {
    if (!s.device) return []
    const t = s.device.device_type
    const height = heightOf(s.device)
    return [
      {
        ...s.device,
        din_rail: {
          id: strip.rail.id,
          label: "",
          profile: strip.rail.profile,
        },
        din_offset_mm: s.x,
        // A body needs a width and a height to be drawn: a type without
        // them draws at the strip's defaults.
        device_type: t
          ? {
              ...t,
              width_mm: s.width,
              height_mm: height,
              din_rail_mm: t.din_rail_mm ?? height / 2,
            }
          : t,
      },
    ]
  })
}

/** What the station page says where slot order and placement disagree. */
export type StationNotice =
  | { kind: "split"; text: string }
  | { kind: "order"; text: string }
  | { kind: "loose"; text: string }

export function stationNotices(layout: StationLayout | null): StationNotice[] {
  if (!layout || layout.placed === 0) return []
  const out: StationNotice[] = []
  if (layout.rails > 1)
    out.push({
      kind: "split",
      text:
        layout.cabinets > 1
          ? `Split across ${layout.cabinets} cabinets`
          : `Split across ${layout.rails} rails`,
    })
  if (layout.loose > 0)
    out.push({
      kind: "loose",
      text: `${layout.loose} not on the rail`,
    })
  if (layout.rails === 1 && !layout.order)
    out.push({ kind: "order", text: "Rail order differs" })
  return out
}

/** The slot after the last, or the first slot of an empty station. */
export function nextSlot(station: Pick<Station, "first_slot" | "members">) {
  const slots = (station.members ?? []).map((m) => m.slot)
  return slots.length ? Math.max(...slots) + 1 : station.first_slot
}

/** A suggested name for a new module: the station's, then its slot -
 * "Line-2-PLC-S4". Bumped while a member already has it. */
export function moduleName(
  station: Pick<Station, "name" | "members">,
  slot: number
) {
  const taken = new Set((station.members ?? []).map((m) => m.name))
  let n = slot
  let name = `${station.name}-S${n}`
  while (taken.has(name)) name = `${station.name}-S${++n}`
  return name
}

/** `order` with the member `id` moved to index `to`. */
export function moveInOrder(order: string[], id: string, to: number) {
  const rest = order.filter((x) => x !== id)
  const at = Math.max(0, Math.min(to, rest.length))
  return [...rest.slice(0, at), id, ...rest.slice(at)]
}
