import type { CabinetDuct, DinRail } from "@/lib/api"
import { freeGaps, railSpans } from "@/lib/din-geometry"
import type { RailDevice, RailSpan } from "@/lib/din-geometry"
import { SLOT_PITCH_MM, ductRect } from "@/lib/plate-parts"

// How a cabinet's plate is drawn (#277): the frame around it, each device's
// name on its body, and each rail's label beside its devices. The plate on
// the page (components/cabinet-elevation.tsx, cabinet-devices.tsx) and its
// exported drawing (lib/elevation/cabinet-svg.ts) follow these rules, so a
// file says what the screen says.

/** The drawing's frame, mm, from the plate's top-left corner: the box,
 * centred on the plate, when both its sides are known, else the plate - with
 * a margin so the outline's own pixel is never cut off. */
export function plateView(
  width: number,
  height: number,
  outerWidth?: number | null,
  outerHeight?: number | null
): {
  x: number
  y: number
  w: number
  h: number
  box: { w: number; h: number } | null
} {
  const box =
    outerWidth != null && outerHeight != null
      ? { w: Math.max(outerWidth, width), h: Math.max(outerHeight, height) }
      : null
  const frameW = box?.w ?? width
  const frameH = box?.h ?? height
  const pad = Math.max(frameW, frameH) * 0.01
  return {
    x: -(frameW - width) / 2 - pad,
    y: -(frameH - height) / 2 - pad,
    w: frameW + 2 * pad,
    h: frameH + 2 * pad,
    box,
  }
}

/** Screen pixels: a device name's size, the strip it sits in, and its
 * inset. */
export const NAME_PX = 10
export const STRIP_PX = 16
const INSET_PX = 3
/** A character of the name is about this wide, as a share of its size. */
const CHAR_EM = 0.6
/** A rail's label, as the plate writes it. */
export const RAIL_LABEL_PX = 11

/** The name cut to what fits `lengthPx`, with the one-character ellipsis;
 * empty when not even three of its characters do. */
export function fitName(name: string, lengthPx: number): string {
  const room = Math.floor((lengthPx - 2 * INSET_PX) / (NAME_PX * CHAR_EM))
  if (name.length <= room) return name
  return room >= 4 ? `${name.slice(0, room - 1)}…` : ""
}

/** How a body carries its name: across its top while the name fits there;
 * else down its middle when the body stands tall and more of the name fits
 * that way - DIN gear is mostly narrow and tall, and the rack's side lane
 * writes its strips' names the same way. Cut to the room it has, or left
 * out under three characters. A photo keeps the name across its top, so the
 * picture stays whole. */
export function nameLayout(
  name: string,
  widthPx: number,
  heightPx: number,
  photo: boolean
): { text: string; vertical: boolean } | null {
  const across = heightPx >= STRIP_PX ? fitName(name, widthPx) : ""
  if (across !== name && !photo && widthPx >= STRIP_PX && heightPx > widthPx) {
    const down = fitName(name, heightPx)
    if (down.length > across.length) return { text: down, vertical: true }
  }
  return across ? { text: across, vertical: false } : null
}

/** Where a rail's label goes, from its left end: the first free stretch it
 * fits in, or - on a full rail - the left end, `covered`, over the first
 * device. `width` is what the label takes, in plate mm. */
export function railTagAt(
  rail: Pick<DinRail, "id" | "label" | "length_mm">,
  devices: readonly (RailDevice & { din_rail: { id: string } | null })[],
  px: (n: number) => number,
  /** More of the rail to stay off, besides its devices. */
  also: RailSpan[] = []
): { offset: number; width: number; covered: boolean } {
  const width = px(rail.label.length * RAIL_LABEL_PX * CHAR_EM + 9)
  const taken = [
    ...railSpans(devices.filter((d) => d.din_rail?.id === rail.id)),
    ...also,
  ]
  const gap = freeGaps(rail.length_mm, taken).find(
    ([start, end]) => end - start >= width
  )
  return gap
    ? { offset: gap[0], width, covered: false }
    : { offset: 0, width, covered: true }
}

/** How deep a hole in a side is drawn into the edge of the box, px. */
export const HOLE_NOTCH_PX = 7

/** A duct's label, px. */
export const DUCT_LABEL_PX = 10

/** The lines in a duct, as an SVG path in plate mm: a tick at each slot down
 * both walls - a line along each solid one - and, with no lid, the edges of
 * the open channel. */
export function ductWalls(
  d: Pick<
    CabinetDuct,
    | "orientation"
    | "x_mm"
    | "y_mm"
    | "length_mm"
    | "width_mm"
    | "slotted"
    | "lid"
  >
): string {
  const r = ductRect(d)
  const n = (v: number) => String(Math.round(v * 10) / 10)
  const flat = d.orientation === "horizontal"
  const wall = Math.min(6, d.width_mm / 4)
  /** From `a` to `b` along the duct and across it. */
  const line = (a: [number, number], b: [number, number]) =>
    flat
      ? `M${n(r.x + a[0])} ${n(r.y + a[1])}L${n(r.x + b[0])} ${n(r.y + b[1])}`
      : `M${n(r.x + a[1])} ${n(r.y + a[0])}L${n(r.x + b[1])} ${n(r.y + b[0])}`
  const out: string[] = []
  if (d.slotted) {
    for (let at = SLOT_PITCH_MM; at < d.length_mm; at += SLOT_PITCH_MM)
      out.push(
        line([at, 0], [at, wall]),
        line([at, d.width_mm - wall], [at, d.width_mm])
      )
  }
  if (!d.slotted || !d.lid)
    out.push(
      line([0, wall], [d.length_mm, wall]),
      line([0, d.width_mm - wall], [d.length_mm, d.width_mm - wall])
    )
  return out.join("")
}

/** Where a duct's label starts, in its middle line; null where the duct is
 * too narrow or too short for it. */
export function ductTextAt(
  d: Pick<
    CabinetDuct,
    "label" | "orientation" | "x_mm" | "y_mm" | "length_mm" | "width_mm"
  >,
  px: (n: number) => number
): { x: number; y: number } | null {
  const long = px(d.label.length * DUCT_LABEL_PX * CHAR_EM + 12)
  if (d.width_mm < px(DUCT_LABEL_PX) || d.length_mm < long) return null
  const across = d.width_mm / 2
  return d.orientation === "horizontal"
    ? { x: d.x_mm + px(6), y: d.y_mm + across }
    : { x: d.x_mm + across, y: d.y_mm + px(6) }
}
