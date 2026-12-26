import type { QueryClient } from "@tanstack/react-query"

import type {
  Device,
  DeviceTypeMini,
  DinProfile,
  DinRail,
  Station,
  StationLayout,
  StationMember,
} from "@/lib/api"
import { PROFILE_HEIGHT_MM } from "@/lib/din-geometry"

// PLC stations (#570): what the station page, its slot table and the device
// page share - the cached views a station write changes, the strip the
// Front view draws, and the notices where slot order and the rail disagree.

/** Every cached view a station or a member's slot shows in. */
export const STATION_VIEW_KEYS: string[][] = [
  ["stations"],
  ["station"],
  ["station-members"],
  ["station-models"],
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
  d?.device_type?.width_mm || m.device_type?.width_mm || DEFAULT_MODULE_MM

const heightOf = (d: Device | null): number =>
  d?.device_type?.height_mm || DEFAULT_MODULE_HEIGHT_MM

/** Where the rail crosses a module, mm below its top edge. */
const railAtOf = (d: Device | null): number =>
  d?.device_type?.din_rail_mm ?? heightOf(d) / 2

/** The rail a station hangs on that has none: a profile every module's type
 * mounts on, a PLC's own rail before the general TS 35; else TS 35. */
function sharedProfile(devices: (Device | null)[]): DinProfile {
  const lists = devices.flatMap((d) =>
    d?.device_type?.din_profiles.length ? [d.device_type.din_profiles] : []
  )
  const shared = (lists.at(0) ?? []).filter((p) =>
    lists.every((list) => list.includes(p))
  )
  return shared.find((p) => p !== "ts35") ?? "ts35"
}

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
  // The rail crosses every module where its type says, so the strip reaches
  // as far above it and below it as any module does.
  const above = Math.max(0, ...slots.map((s) => railAtOf(s.device)))
  const below = Math.max(
    0,
    ...slots.map((s) => heightOf(s.device) - railAtOf(s.device))
  )
  const spare = Math.max(0, DEFAULT_MODULE_HEIGHT_MM - above - below)
  const height = above + below + spare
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
      profile:
        layout?.rail?.profile ?? sharedProfile(slots.map((s) => s.device)),
      x_mm: STRIP_MARGIN_MM,
      y_mm: STRIP_MARGIN_MM + spare / 2 + above,
      // The rail runs under the modules only: the "Add module" slot after
      // them stays an empty dashed outline.
      length_mm: Math.max(at, 1),
    },
  }
}

/** What a module without a type is drawn as: a plain body. */
const NO_TYPE: DeviceTypeMini = {
  id: "",
  name: "",
  manufacturer: null,
  manufacturer_id: null,
  u_height: 0,
  rack_width: "full",
  is_full_depth: false,
  width_mm: null,
  height_mm: null,
  din_profiles: [],
  din_rail_mm: null,
  front_image: null,
  rear_image: null,
}

/** The members' device rows put on the virtual rail at their strip
 * offsets, so the cabinet plate's renderers draw them as they hang. */
export function stripDevices(strip: StationStrip): Device[] {
  return strip.slots.flatMap((s) => {
    if (!s.device) return []
    const t = s.device.device_type ?? NO_TYPE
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
        device_type: {
          ...t,
          width_mm: s.width,
          height_mm: heightOf(s.device),
          din_rail_mm: railAtOf(s.device),
        },
      },
    ]
  })
}

/** How far the rail runs past the modules in 3D, mm: enough to read as one. */
export const RAIL_OVERHANG_MM = 15

/** A station by itself, as the cabinet's 3D renderer takes a plate: one rail
 * from the left edge, the devices on it, and the size of the whole, mm. */
export interface StationPlate {
  rail: DinRail
  devices: Device[]
  width: number
  height: number
}

/** The strip as a plate for the 3D view: the modules at their strip offsets
 * on a rail a little longer than they are, nothing round them. */
export function stationPlate(strip: StationStrip): StationPlate {
  const over = RAIL_OVERHANG_MM
  const width = strip.rail.length_mm + 2 * over
  const railH = PROFILE_HEIGHT_MM[strip.rail.profile]
  // Its top and bottom: the modules', or the rail's where that is taller.
  const railAt = strip.rail.y_mm - STRIP_MARGIN_MM
  const above = Math.max(railAt, railH / 2)
  const below = Math.max(strip.height - railAt, railH / 2)
  return {
    rail: { ...strip.rail, x_mm: 0, y_mm: above, length_mm: width },
    devices: stripDevices(strip).map((d) => ({
      ...d,
      din_offset_mm: (d.din_offset_mm ?? 0) + over,
    })),
    width,
    height: above + below,
  }
}

/** The cabinet a station's 3D view opens: the one all its modules hang in.
 * Null when they hang in several, or some hang nowhere - the station is
 * drawn by itself then. */
export function stationCabinet(
  station: Pick<Station, "members" | "layout">
): string | null {
  const members = station.members ?? []
  if (station.layout?.cabinets !== 1) return null
  if (!members.every((m) => m.din_rail && m.cabinet)) return null
  return members.at(0)?.cabinet?.id ?? null
}

/** Space kept between two modules' captions, px. */
const CAPTION_GAP_PX = 6

/** Whether every caption fits under its own module, so none runs into the
 * next: all of them show, or none. Widths in px, one per module. */
export function captionsFit(captions: number[], modules: number[]): boolean {
  return captions.every((w, i) => w + CAPTION_GAP_PX <= (modules[i] ?? 0))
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
