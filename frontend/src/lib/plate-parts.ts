import type {
  CabinetDuct,
  CabinetHole,
  CabinetHoleSide,
  CabinetSizes,
  DeviceTypeMini,
} from "@/lib/api"
import { band, deviceBody, fmtMm, roundMm, span } from "@/lib/din-geometry"
import type { RailGeometry, RailNeighbour } from "@/lib/din-geometry"

// Wiring ducts and cable holes in a cabinet: the TS twin of
// `api/cabinet_ducts.py` and `api/cabinet_holes.py`, so the plate editor says
// what the server would, in its words, before anything is sent. Comparisons
// are in whole tenths of a millimetre, as in lib/din-geometry.ts.

export interface PlateRect {
  x: number
  y: number
  w: number
  h: number
}

export type PartErrors = Record<string, string[] | undefined>

export const hasErrors = (e: PartErrors) =>
  Object.values(e).some((m) => !!m?.length)

const t = (v: number) => Math.round(v * 10)

function put(errors: PartErrors, field: string, message: string) {
  ;(errors[field] ??= []).push(message)
}

/** Rectangles that only touch do not overlap. */
export const rectsOverlap = (a: PlateRect, b: PlateRect) =>
  t(a.x) < t(b.x) + t(b.w) &&
  t(b.x) < t(a.x) + t(a.w) &&
  t(a.y) < t(b.y) + t(b.h) &&
  t(b.y) < t(a.y) + t(a.h)

// ── ducts ───────────────────────────────────────────────────────────────────

export type DuctGeometry = Omit<CabinetDuct, "id">

/** The pitch of the slots in a duct's walls, and a slot's width, mm. */
export const SLOT_PITCH_MM = 12.5
export const SLOT_MM = 5

/** What a duct covers on the plate. */
export function ductRect(
  d: Pick<
    DuctGeometry,
    "orientation" | "x_mm" | "y_mm" | "length_mm" | "width_mm"
  >
): PlateRect {
  const across = d.orientation === "horizontal"
  return {
    x: d.x_mm,
    y: d.y_mm,
    w: across ? d.length_mm : d.width_mm,
    h: across ? d.width_mm : d.length_mm,
  }
}

export function railRect(
  r: Pick<RailGeometry, "profile" | "x_mm" | "y_mm" | "length_mm">
): PlateRect {
  const [left, right] = span(r)
  const [top, bottom] = band(r)
  return { x: left, y: top, w: right - left, h: bottom - top }
}

/** A device on the plate, by name. */
export interface PlateBody {
  name: string
  rect: PlateRect
}

/** Field errors per duct, in input order - `duct_errors` on the server. */
export function ductErrors(
  ducts: DuctGeometry[],
  sizes: Pick<
    CabinetSizes,
    "inner_width_mm" | "inner_height_mm" | "outer_depth_mm"
  >,
  rails: RailGeometry[] = [],
  bodies: PlateBody[] = []
): PartErrors[] {
  const seen = new Set<string>()
  const { inner_width_mm: w, inner_height_mm: h, outer_depth_mm: depth } = sizes
  return ducts.map((d, i) => {
    const errors: PartErrors = {}
    if (seen.has(d.label)) put(errors, "label", "Another duct has this label.")
    seen.add(d.label)
    const across = d.orientation === "horizontal"
    const box = ductRect(d)
    if (t(box.x) + t(box.w) > t(w))
      put(
        errors,
        across ? "length_mm" : "x_mm",
        `Runs past the plate's right edge (${fmtMm(w)} mm).`
      )
    if (t(box.y) + t(box.h) > t(h))
      put(
        errors,
        across ? "y_mm" : "length_mm",
        `Runs past the plate's bottom edge (${fmtMm(h)} mm).`
      )
    if (depth != null && t(d.depth_mm) > t(depth))
      put(errors, "depth_mm", `Deeper than the cabinet (${fmtMm(depth)} mm).`)
    const where = across ? "y_mm" : "x_mm"
    const twin = ducts
      .slice(0, i)
      .find(
        (o) => o.orientation === d.orientation && rectsOverlap(box, ductRect(o))
      )
    if (twin) put(errors, where, `Overlaps duct ${twin.label}.`)
    const rail = rails.find((r) => rectsOverlap(box, railRect(r)))
    const body = bodies.find((b) => rectsOverlap(box, b.rect))
    if (rail) put(errors, where, `Lies over rail ${rail.label}.`)
    else if (body) put(errors, where, `Lies over ${body.name}.`)
    return errors
  })
}

/** The widths a duct is sold in, the widest first. */
const DUCT_WIDTHS = [40, 30, 25, 15]

/** The first label of a kind no row has: "D1", "D2", … */
export function nextLabel(prefix: string, labels: string[]): string {
  const used = new Set(labels.map((l) => l.trim()))
  let n = 1
  while (used.has(`${prefix}${n}`)) n++
  return `${prefix}${n}`
}

/** The duct "Add duct" adds: across the whole plate in the first free strip
 * from the top - against the edge at the top and bottom, in the middle
 * between two rails - then down the left and right edge. With no room
 * anywhere, across the top, to be moved by hand. */
export function newDuct(
  ducts: DuctGeometry[],
  sizes: Pick<
    CabinetSizes,
    "inner_width_mm" | "inner_height_mm" | "outer_depth_mm"
  >,
  rails: RailGeometry[] = [],
  bodies: PlateBody[] = [],
  labels: string[] = ducts.map((d) => d.label)
): DuctGeometry {
  const { inner_width_mm: w, inner_height_mm: h } = sizes
  const last = ducts.at(-1)
  const base = {
    label: nextLabel("D", labels),
    depth_mm:
      last?.depth_mm ??
      Math.max(10, Math.min(60, sizes.outer_depth_mm ?? Infinity)),
    slotted: last?.slotted ?? true,
    lid: last?.lid ?? true,
  }
  const at = (
    orientation: DuctGeometry["orientation"],
    x: number,
    y: number,
    width: number
  ): DuctGeometry => ({
    ...base,
    orientation,
    x_mm: roundMm(x),
    y_mm: roundMm(y),
    length_mm: orientation === "horizontal" ? w : h,
    width_mm: width,
  })
  /** The free strips across the plate, top to bottom. */
  const between = (parts: PlateRect[]) => {
    const strips: [number, number][] = []
    let from = 0
    for (const r of [...parts].sort((a, b) => a.y - b.y)) {
      if (r.y > from) strips.push([from, r.y])
      from = Math.max(from, r.y + r.h)
    }
    if (from < h) strips.push([from, h])
    return strips
  }
  const gear = [...rails.map(railRect), ...bodies.map((b) => b.rect)]
  const across = ducts
    .filter((d) => d.orientation === "horizontal")
    .map(ductRect)
  const fits = (d: DuctGeometry) =>
    !hasErrors(ductErrors([...ducts, d], sizes, rails, bodies)[ducts.length])
  // A strip with no duct yet comes first, then what is left beside one.
  const empty = between(gear).filter(
    ([top, bottom]) => !across.some((r) => r.y < bottom && top < r.y + r.h)
  )
  for (const strips of [empty, between([...gear, ...across])])
    for (const width of DUCT_WIDTHS) {
      for (const [top, bottom] of strips) {
        if (bottom - top < width) continue
        const y =
          top === 0
            ? 0
            : bottom === h
              ? h - width
              : Math.round((top + bottom - width) / 2)
        const d = at("horizontal", 0, y, width)
        if (fits(d)) return d
      }
    }
  for (const width of DUCT_WIDTHS)
    for (const x of [0, w - width]) {
      const d = at("vertical", x, 0, width)
      if (fits(d)) return d
    }
  return at("horizontal", 0, 0, 40)
}

/** A duct turned the other way, as long as the plate lets it be; one that ran
 * the whole plate still does. */
export function turnDuct(
  d: DuctGeometry,
  sizes: Pick<CabinetSizes, "inner_width_mm" | "inner_height_mm">
): Pick<DuctGeometry, "orientation" | "x_mm" | "y_mm" | "length_mm"> {
  const { inner_width_mm: w, inner_height_mm: h } = sizes
  const across = d.orientation === "horizontal"
  const [from, to] = across ? [w, h] : [h, w]
  const length =
    t(d.length_mm) >= t(from) ? to : roundMm(Math.min(d.length_mm, to))
  const keep = (v: number, room: number) =>
    roundMm(Math.max(0, Math.min(v, room)))
  return {
    orientation: across ? "vertical" : "horizontal",
    length_mm: length,
    x_mm: keep(d.x_mm, w - (across ? d.width_mm : length)),
    y_mm: keep(d.y_mm, h - (across ? length : d.width_mm)),
  }
}

/** Where a dragged duct goes: on the plate, its edges against an edge of the
 * plate or of `others` that is within `tolerance`. */
export function placeDuct(
  d: DuctGeometry,
  x: number,
  y: number,
  sizes: Pick<CabinetSizes, "inner_width_mm" | "inner_height_mm">,
  others: PlateRect[],
  tolerance: number
): { x_mm: number; y_mm: number } {
  const box = ductRect(d)
  const snap = (v: number, size: number, edges: number[]) => {
    let best = v
    let gap = tolerance
    for (const e of edges)
      for (const c of [e, e - size]) {
        const off = Math.abs(c - v)
        if (off <= gap) {
          best = c
          gap = off
        }
      }
    return best
  }
  const keep = (v: number, room: number) =>
    roundMm(Math.max(0, Math.min(v, room)))
  const { inner_width_mm: w, inner_height_mm: h } = sizes
  return {
    x_mm: keep(
      snap(x, box.w, [0, w, ...others.flatMap((o) => [o.x, o.x + o.w])]),
      w - box.w
    ),
    y_mm: keep(
      snap(y, box.h, [0, h, ...others.flatMap((o) => [o.y, o.y + o.h])]),
      h - box.h
    ),
  }
}

/** The stretches of a rail a device of this type can't use, because a duct is
 * in the way of its body - named as the server names them, beside the devices
 * already there. */
export function ductNeighbours(
  ducts: readonly CabinetDuct[],
  rail: Pick<RailGeometry, "x_mm" | "y_mm" | "length_mm">,
  type:
    | Pick<DeviceTypeMini, "width_mm" | "height_mm" | "din_rail_mm">
    | null
    | undefined
): RailNeighbour[] {
  const body = deviceBody(rail, 0, type ?? null)
  if (!body) return []
  return ducts.flatMap((d) => {
    const r = ductRect(d)
    if (t(r.y) >= t(body.y + body.height) || t(r.y + r.h) <= t(body.y))
      return []
    const from = Math.max(0, roundMm(r.x - rail.x_mm))
    const to = Math.min(rail.length_mm, roundMm(r.x + r.w - rail.x_mm))
    return from < to
      ? [{ name: `duct ${d.label}`, span: [from, to] as [number, number] }]
      : []
  })
}

// ── holes ───────────────────────────────────────────────────────────────────

export type HoleGeometry = Omit<CabinetHole, "id">

export const HOLE_SIDES: { value: CabinetHoleSide; label: string }[] = [
  { value: "top", label: "Top" },
  { value: "bottom", label: "Bottom" },
  { value: "left", label: "Left" },
  { value: "right", label: "Right" },
  { value: "rear", label: "Rear" },
]

/** A side's size: along it, and across it - null for a depth nobody gave. A
 * cabinet without an outer size has its plate's. */
export function sideSize(
  side: CabinetHoleSide,
  s: CabinetSizes
): [number, number | null] {
  const w = s.outer_width_mm ?? s.inner_width_mm
  const h = s.outer_height_mm ?? s.inner_height_mm
  if (side === "rear") return [w, h]
  return [side === "top" || side === "bottom" ? w : h, s.outer_depth_mm]
}

/** Half a hole along its side and across it. */
export function holeHalf(
  h: Pick<HoleGeometry, "shape" | "width_mm" | "height_mm">
): [number, number] {
  const w = h.width_mm / 2
  return [w, h.shape === "round" ? w : (h.height_mm ?? h.width_mm) / 2]
}

function holesOverlap(a: HoleGeometry, b: HoleGeometry): boolean {
  const dx = Math.abs(a.along_mm - b.along_mm)
  const dy = Math.abs(a.across_mm - b.across_mm)
  const [aw, ah] = holeHalf(a)
  const [bw, bh] = holeHalf(b)
  const nearer = (d2: number, r: number) => d2 < r * r - 1e-6
  if (a.shape === "round" && b.shape === "round")
    return nearer(dx * dx + dy * dy, aw + bw)
  if (a.shape !== "round" && b.shape !== "round")
    return dx < aw + bw - 1e-6 && dy < ah + bh - 1e-6
  const [r, w, h] = a.shape === "round" ? [aw, bw, bh] : [bw, aw, ah]
  return nearer(Math.max(dx - w, 0) ** 2 + Math.max(dy - h, 0) ** 2, r)
}

/** Field errors per hole, in input order - `hole_errors` on the server. */
export function holeErrors(
  holes: HoleGeometry[],
  sizes: CabinetSizes
): PartErrors[] {
  const seen = new Set<string>()
  return holes.map((h, i) => {
    const errors: PartErrors = {}
    if (seen.has(h.label)) put(errors, "label", "Another hole has this label.")
    seen.add(h.label)
    if (h.shape === "rectangular" && h.height_mm == null) {
      put(errors, "height_mm", "A rectangular hole needs a height.")
      return errors
    }
    const size = sideSize(h.side, sizes)
    const half = holeHalf(h)
    ;(["along_mm", "across_mm"] as const).forEach((f, axis) => {
      const room = size[axis]
      if (h[f] - half[axis] < -1e-6)
        put(errors, f, "Runs past the edge of the side.")
      else if (room != null && h[f] + half[axis] > room + 1e-6)
        put(errors, f, `Runs past the edge of the side (${fmtMm(room)} mm).`)
    })
    const hit = holes
      .slice(0, i)
      .find((o) => o.side === h.side && holesOverlap(h, o))
    if (hit) put(errors, "along_mm", `Overlaps hole ${hit.label}.`)
    return errors
  })
}

/** The hole "Add hole" adds: like the last one, beside it, in the same side;
 * the first in the middle of the top. */
export function newHole(
  holes: HoleGeometry[],
  sizes: CabinetSizes,
  labels: string[] = holes.map((h) => h.label)
): HoleGeometry {
  const last = holes.at(-1)
  const label = nextLabel("H", labels)
  const [room, depth] = sideSize(last?.side ?? "top", sizes)
  const base: HoleGeometry = last
    ? { ...last, label }
    : {
        label,
        side: "top",
        shape: "round",
        along_mm: roundMm(room / 2),
        across_mm: roundMm((depth ?? 200) / 2),
        width_mm: 25,
        height_mm: null,
      }
  const fits = (along: number) =>
    !hasErrors(
      holeErrors([...holes, { ...base, along_mm: along }], sizes)[holes.length]
    )
  const step = base.width_mm * 1.6
  const from = base.along_mm
  for (let n = last ? 1 : 0; n * step < room; n++)
    for (const at of [from + n * step, from - n * step]) {
      const along = Math.round(at)
      if (fits(along)) return { ...base, along_mm: along }
    }
  return base
}

/** A hole moved to another side: the same place along it, kept inside. */
export function moveHoleTo(
  h: HoleGeometry,
  side: CabinetHoleSide,
  sizes: CabinetSizes
): Pick<HoleGeometry, "side" | "along_mm" | "across_mm"> {
  const [room, across] = sideSize(side, sizes)
  const [w, v] = holeHalf(h)
  const keep = (at: number, half: number, size: number | null) =>
    roundMm(Math.max(half, size == null ? at : Math.min(at, size - half)))
  return {
    side,
    along_mm: keep(h.along_mm, w, room),
    across_mm:
      side === "rear" && across != null && h.side !== "rear"
        ? roundMm(across - v - Math.min(50, across / 10))
        : keep(h.across_mm, v, across),
  }
}

/** Where a hole is drawn on the plate, in its millimetres: at the rear as it
 * is; in any other side as a notch `thick` mm deep in that edge of the box. */
export function holeRect(
  h: HoleGeometry,
  sizes: CabinetSizes,
  thick: number
): PlateRect & { round: boolean } {
  const outerW = Math.max(
    sizes.outer_width_mm ?? sizes.inner_width_mm,
    sizes.inner_width_mm
  )
  const outerH = Math.max(
    sizes.outer_height_mm ?? sizes.inner_height_mm,
    sizes.inner_height_mm
  )
  const left = (sizes.inner_width_mm - outerW) / 2
  const top = (sizes.inner_height_mm - outerH) / 2
  const [w, v] = holeHalf(h)
  if (h.side === "rear")
    return {
      x: left + h.along_mm - w,
      y: top + h.across_mm - v,
      w: 2 * w,
      h: 2 * v,
      round: h.shape === "round",
    }
  const along = { top, bottom: top + outerH - thick, left: 0, right: 0 }
  if (h.side === "top" || h.side === "bottom")
    return {
      x: left + h.along_mm - w,
      y: along[h.side],
      w: 2 * w,
      h: thick,
      round: false,
    }
  return {
    x: h.side === "left" ? left : left + outerW - thick,
    y: top + h.along_mm - w,
    w: thick,
    h: 2 * w,
    round: false,
  }
}

/** A hole moved on the drawing by `dx`, `dy` mm, kept inside its side. */
export function dragHole(
  h: HoleGeometry,
  dx: number,
  dy: number,
  sizes: CabinetSizes
): Pick<HoleGeometry, "along_mm" | "across_mm"> {
  const [room, across] = sideSize(h.side, sizes)
  const [w, v] = holeHalf(h)
  const keep = (at: number, half: number, size: number) =>
    roundMm(Math.max(half, Math.min(at, size - half)))
  const flat = h.side === "top" || h.side === "bottom" || h.side === "rear"
  return {
    along_mm: keep(h.along_mm + (flat ? dx : dy), w, room),
    across_mm:
      h.side === "rear" && across != null
        ? keep(h.across_mm + dy, v, across)
        : h.across_mm,
  }
}

/** "Ø 25 mm" or "200 × 60 mm". */
export function holeSize(
  h: Pick<HoleGeometry, "shape" | "width_mm" | "height_mm">
): string {
  return h.shape === "round"
    ? `Ø ${fmtMm(h.width_mm)} mm`
    : `${fmtMm(h.width_mm)} × ${fmtMm(h.height_mm ?? h.width_mm)} mm`
}

// ── what an editor holds ────────────────────────────────────────────────────

/** A number as typed: its value, or what is wrong with it, in the words the
 * server's fields use. */
export function readMm(
  text: string,
  min: number,
  max: number
): { value: number | null; error?: string } {
  const v = Number(text.trim())
  if (text.trim() === "" || !Number.isFinite(v))
    return { value: null, error: "A valid number is required." }
  if (Math.abs(v * 10 - Math.round(v * 10)) > 1e-6)
    return {
      value: v,
      error: "Ensure that there are no more than 1 decimal places.",
    }
  if (v < min)
    return {
      value: v,
      error: `Ensure this value is greater than or equal to ${min}.`,
    }
  if (v > max)
    return {
      value: v,
      error: `Ensure this value is less than or equal to ${max}.`,
    }
  return { value: v }
}

const readLabel = (text: string): { label: string; error?: string } => {
  const label = text.trim()
  if (!label) return { label, error: "This field may not be blank." }
  return label.length > 32
    ? { label, error: "Ensure this field has no more than 32 characters." }
    : { label }
}

/** The numbers of a row, read by field: `null` while one does not parse. */
function readNumbers<F extends string>(
  draft: Record<F, string>,
  fields: readonly (readonly [F, number, number])[],
  errors: PartErrors
): Record<F, number> | null {
  const out = {} as Record<F, number>
  let parsed = true
  for (const [f, min, max] of fields) {
    const { value, error } = readMm(draft[f], min, max)
    if (error) errors[f] = [error]
    if (value == null) parsed = false
    else out[f] = value
  }
  return parsed ? out : null
}

/** A duct and a hole as the editor holds them, their numbers as typed. */
export interface DuctDraft {
  label: string
  orientation: CabinetDuct["orientation"]
  x_mm: string
  y_mm: string
  length_mm: string
  width_mm: string
  depth_mm: string
  slotted: boolean
  lid: boolean
}

export interface HoleDraft {
  label: string
  side: CabinetHoleSide
  shape: CabinetHole["shape"]
  along_mm: string
  across_mm: string
  width_mm: string
  height_mm: string
}

const DUCT_NUMBERS = [
  ["x_mm", 0, 5000],
  ["y_mm", 0, 5000],
  ["length_mm", 10, 5000],
  ["width_mm", 10, 500],
  ["depth_mm", 10, 500],
] as const
const HOLE_NUMBERS = [
  ["along_mm", 0, 5000],
  ["across_mm", 0, 5000],
  ["width_mm", 1, 5000],
] as const

export function parseDuct(d: DuctDraft): {
  part: DuctGeometry | null
  errors: PartErrors
} {
  const errors: PartErrors = {}
  const { label, error } = readLabel(d.label)
  if (error) errors.label = [error]
  const n = readNumbers(d, DUCT_NUMBERS, errors)
  return {
    part: n && {
      label,
      orientation: d.orientation,
      ...n,
      slotted: d.slotted,
      lid: d.lid,
    },
    errors,
  }
}

export function parseHole(d: HoleDraft): {
  part: HoleGeometry | null
  errors: PartErrors
} {
  const errors: PartErrors = {}
  const { label, error } = readLabel(d.label)
  if (error) errors.label = [error]
  const n = readNumbers(d, HOLE_NUMBERS, errors)
  let height: number | null = null
  if (d.shape === "rectangular" && d.height_mm.trim() === "") {
    errors.height_mm = ["A rectangular hole needs a height."]
  } else if (d.shape === "rectangular") {
    const read = readMm(d.height_mm, 1, 5000)
    if (read.error) errors.height_mm = [read.error]
    height = read.value
  }
  return {
    part: n && {
      label,
      side: d.side,
      shape: d.shape,
      ...n,
      height_mm: height,
    },
    errors,
  }
}

export const ductDraft = (d: DuctGeometry): DuctDraft => ({
  label: d.label,
  orientation: d.orientation,
  x_mm: String(d.x_mm),
  y_mm: String(d.y_mm),
  length_mm: String(d.length_mm),
  width_mm: String(d.width_mm),
  depth_mm: String(d.depth_mm),
  slotted: d.slotted,
  lid: d.lid,
})

export const holeDraft = (h: HoleGeometry): HoleDraft => ({
  label: h.label,
  side: h.side,
  shape: h.shape,
  along_mm: String(h.along_mm),
  across_mm: String(h.across_mm),
  width_mm: String(h.width_mm),
  height_mm: h.height_mm == null ? "" : String(h.height_mm),
})
