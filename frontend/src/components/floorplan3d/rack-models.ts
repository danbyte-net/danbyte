import { OPENING_MM, PANEL_MM } from "@/lib/faceplate-geometry"

import { isReversed, modelFrontM, modelOriginM } from "@/lib/rack-mount"

import { deviceYM, mm, rackFrontZM, shelfSizeM } from "./world"
import type { SceneDevice, SceneRack } from "./world"

/**
 * Racked devices drawing their 3D models (docs/features/floor-plans.md →
 * 3D models in racks): the pure part - where a fitted model sits in its
 * rack slot, which level of detail a device wants at its size on screen,
 * and how the room's triangle budget is shared out. No three.js objects, so it
 * tests without a canvas; rack-model-draw.tsx applies it.
 *
 * A model's fitted frame (device-model `fittedModel`) stands it on its own
 * origin, centred across and front to back, its front on −Z. A rack's
 * frame has its front plane on −Z too (rack-mesh), so a front-mounted
 * device needs no turn and a rear-mounted one a half turn about Y.
 */

/** The width a racked device's front spans (m): the rail opening plus the
 * mounting ears - a 19" rack's 482.6 mm frame. Half-width gear spans half
 * of it. */
export function rackFrameWidthM(rack: Pick<SceneRack, "width">): number {
  const opening = OPENING_MM[rack.width] ?? PANEL_MM.opening
  return mm(opening + (PANEL_MM.earWidth - PANEL_MM.opening))
}

/** The box a racked device's model is fitted into (m): the frame width
 * (half of it for half-width gear) and its units tall. Depth is left to
 * the model - it keeps its own proportions. Earless gear with a recorded
 * size (world `shelfSizeM`) is fitted to that size instead - never grown
 * to fill the slot, and still no wider than the rail opening nor taller
 * than its units; a model wider than the frame is shrunk to it either
 * way. */
export function rackSlotTargetM(
  rack: Pick<SceneRack, "width">,
  dev: Pick<
    SceneDevice,
    | "u_height"
    | "rack_width"
    | "rack_mount"
    | "width_mm"
    | "height_mm"
    | "depth_mm"
  >
): { w: number; h: number; d?: number } {
  const frame = rackFrameWidthM(rack)
  const slot = {
    w: dev.rack_width === "half" ? frame / 2 : frame,
    h: mm(Math.max(dev.u_height, 1) * PANEL_MM.uPitch),
  }
  const shelf = shelfSizeM(rack, dev)
  if (!shelf) return slot
  const openM = mm(OPENING_MM[rack.width] ?? PANEL_MM.opening)
  return {
    w: shelf.w ?? Math.min(slot.w, openM),
    h: shelf.h ?? slot.h,
    ...(shelf.d ? { d: shelf.d } : {}),
  }
}

/** Where a fitted model stands in its rack (the rack group's frame, m):
 * its origin's place and its turn about Y. */
export interface SlotPose {
  position: [number, number, number]
  rotY: number
}

/** Where a fitted model's own origin is (device-model `fittedModel`): its
 * z in the fitted frame, from the centre of its box (front on −Z) - the
 * fit's `position[2]`. `generated`: a model Danbyte generated (#544), whose
 * origin is its faceplate with the ears' plate drawn in front of it. */
export interface ModelOrigin {
  z: number
  /** Its x and y there too, for a part placed by its origin alone. */
  x?: number
  y?: number
  generated?: boolean
  /** Where the middle of its loose brackets is, above its bottom (m), when
   * they hold it. */
  earsY?: number
}

/** How far an origin may stand in front of its model's box, or behind
 * its back, and still be taken for the front of its ears (m). Past it the
 * model is placed by its box. */
export const ORIGIN_SLACK_M = 0.01

/**
 * A fitted model's pose in its slot. `size` is the fitted upright size
 * (w, h, d in metres). Its bottom sits on the slot's lowest unit - centred
 * in the slot's height when it is a little shorter, as real gear is - and
 * across where the box would stand (half-width gear on its side).
 *
 * Front to back it stands by its `origin` - the front of its ears in the
 * front position (spec §3) - `modelOriginM` in front of the front rail
 * plane (world `rackRailPlanesM`): the ears' plate on the rail's face, and
 * whatever the model has ahead of its ears (handles, bezels, connectors)
 * standing out in front of the rail, as on a real rack. A rear-mounted one
 * is turned round on the rear rail plane, its offset toward the rear. A
 * reversed one is turned round on its rail, its rear face (its box's back)
 * out by the offset. Without an origin, or with one outside its box (a
 * model not made to the spec), the box's front stands where the ears'
 * front would (`modelFrontM`). A 2-post frame's one rail is mid-depth.
 */
export function rackSlotPose(
  rack: SceneRack,
  dev: SceneDevice,
  rackDepthM: number,
  size: readonly [number, number, number],
  origin: ModelOrigin | null = null
): SlotPose {
  const { y } = deviceYM(rack, dev)
  const slotH = mm(Math.max(dev.u_height, 1) * PANEL_MM.uPitch)
  // Rack gear a little short of its units is centred in them, as its ears
  // hold it; earless shelf gear (world `shelfSizeM`) stands on the lowest.
  // A case in loose brackets hangs where they put it: they fill the units.
  const lift =
    origin?.earsY != null
      ? slotH / 2 - origin.earsY
      : shelfSizeM(rack, dev)
        ? 0
        : Math.max(0, (slotH - size[1]) / 2)
  const openM = mm(OPENING_MM[rack.width] ?? PANEL_MM.opening)
  const x =
    dev.rack_side === "left"
      ? -openM * 0.25
      : dev.rack_side === "right"
        ? openM * 0.25
        : 0
  const rear = dev.face === "rear"
  const reversed = isReversed(dev.rack_mount)
  const turned = rear !== reversed
  // How far the origin stands behind the box's front.
  const back = origin ? origin.z + size[2] / 2 : NaN
  if (
    !reversed &&
    // Loose brackets may stand well ahead of their case.
    (origin?.earsY != null ||
      (back >= -ORIGIN_SLACK_M && back <= size[2] + ORIGIN_SLACK_M))
  ) {
    const at = rackFrontZM(
      rack,
      dev,
      rackDepthM,
      modelOriginM(dev.rack_mount, origin!.generated)
    )
    // Turned round, the origin's z in the fitted frame flips with it.
    const z = rear ? at + origin!.z : at - origin!.z
    return { position: [x, y + lift, z], rotY: turned ? Math.PI : 0 }
  }
  // By the box: its front (a reversed device's rear face, turned round
  // on the same rail) where the ears' front or the faceplate would be.
  const front = rackFrontZM(rack, dev, rackDepthM, modelFrontM(dev.rack_mount))
  const z = rear ? front - size[2] / 2 : front + size[2] / 2
  return { position: [x, y + lift, z], rotY: turned ? Math.PI : 0 }
}

/** A point in a rack's frame in the room: turned by the rack's facing
 * (three's rotation about Y) and moved to its tile's centre. */
export function rackToWorld(
  centre: readonly [number, number],
  rotY: number,
  p: readonly [number, number, number]
): [number, number, number] {
  const c = Math.cos(rotY)
  const s = Math.sin(rotY)
  return [
    centre[0] + c * p[0] + s * p[2],
    p[1],
    centre[1] - s * p[0] + c * p[2],
  ]
}

// ── level of detail ─────────────────────────────────────────────────────────

/** What a racked device draws: its full assembled model, its far copy
 * (instanced across identical devices), or the box with its face photos. */
export type RackModelLevel = "full" | "far" | "box"

/** Switch sizes on screen (CSS px across the device's face - its frame
 * width), each with a gap so a device on the edge doesn't flicker between
 * two looks. At the room's 45° lens in a canvas about 600 px tall (a rack
 * page's), a 19" device turns full within about 3.5 m (back past 4.4 m)
 * and far within about 8.7 m (back past 10.9 m); a bigger canvas, or a
 * zoomed lens, brings the detail in from further off, and half-width
 * gear switches closer. */
export const RACK_FULL_IN_PX = 100
export const RACK_FULL_OUT_PX = 80
export const RACK_FAR_IN_PX = 40
export const RACK_FAR_OUT_PX = 32

/** The level a device wants at `px` across on screen, given the one it
 * has now. */
export function wantedRackLevel(
  px: number,
  current: RackModelLevel
): RackModelLevel {
  const full = current === "full" ? RACK_FULL_OUT_PX : RACK_FULL_IN_PX
  if (px > full) return "full"
  const far = current === "box" ? RACK_FAR_IN_PX : RACK_FAR_OUT_PX
  return px > far ? "far" : "box"
}

/** What a camera's projection gives the screen-size sum: its vertical
 * projection scale (`projectionMatrix[5]`: 1 / tan(fov / 2) × zoom for a
 * perspective lens, 2 / height × zoom for an orthographic one) and
 * whether it is orthographic (no shrinking with distance). */
export interface ScreenLens {
  projY: number
  ortho: boolean
  /** The canvas' height (CSS px). */
  heightPx: number
}

/** How many CSS px `sizeM` metres across spans at `dist` metres from the
 * eye - the distance, not the depth along the view, so a device off to
 * the side reads a little smaller, as it does in the lens' corners. */
export function screenSizePx(
  sizeM: number,
  dist: number,
  lens: ScreenLens
): number {
  const depth = lens.ortho ? 1 : Math.max(dist, 1e-3)
  return (sizeM * lens.projY * lens.heightPx) / (2 * depth)
}

// ── the triangle budget ─────────────────────────────────────────────────────

/** One racked device asking for a model: how big it is on screen (CSS px
 * across its face) and whether it is in view at all, the level it wants,
 * and the triangles each level costs once loaded (null: not loaded yet,
 * or none). */
export interface ModelWant {
  id: string
  px: number
  /** In the camera's view: a device behind the eye or off to the side
   * ranks after every one in view. */
  inView: boolean
  level: "full" | "far"
  full: number | null
  far: number | null
}

/** The share of the budget far copies of the devices up close may take
 * before the biggest of them are raised to full - the rest is kept for
 * those upgrades. Standing at a rack, a few hundred devices are "up
 * close"; their far copies alone would fill the budget. */
export const NEAR_FAR_SHARE = 0.5

/**
 * The level each device gets within `left` triangles, biggest on screen
 * first in each pass (those in view before those out of it):
 *
 * 1. the devices up close (wanting their full model) get their cheap far
 *    copy, up to `NEAR_FAR_SHARE` of the budget;
 * 2. what is left raises the biggest of them to full;
 * 3. everything still a box - up close past the share, or further off -
 *    gets a far copy with the rest.
 *
 * So the device that fills the screen is full, its neighbours aren't
 * boxes, and a hall of far copies never starves either. Every instance
 * counts its triangles - identical devices drawn instanced cost far fewer
 * draw calls, but the GPU still runs every instance's vertices. `limit` caps one device. A
 * device past the budget keeps its box - with its face photos it looks
 * right at that size.
 */
export function allocateModels(
  wants: readonly ModelWant[],
  left: number,
  limit: number
): Map<string, RackModelLevel> {
  const out = new Map<string, RackModelLevel>()
  const order = [...wants].sort(
    (a, b) =>
      Number(b.inView) - Number(a.inView) ||
      b.px - a.px ||
      (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)
  )
  const ok = (n: number | null): n is number => n !== null && n <= limit
  for (const w of order) out.set(w.id, "box")
  const giveFar = (w: ModelWant, floor: number) => {
    if (out.get(w.id) !== "box" || !ok(w.far) || left - w.far < floor) return
    out.set(w.id, "far")
    left -= w.far
  }
  const near = order.filter((w) => w.level === "full")
  const keep = left * (1 - NEAR_FAR_SHARE)
  for (const w of near) giveFar(w, keep)
  for (const w of near) {
    if (!ok(w.full)) continue
    const has = out.get(w.id) === "far" ? w.far! : 0
    if (w.full - has <= left) {
      out.set(w.id, "full")
      left -= w.full - has
    }
  }
  for (const w of order) giveFar(w, 0)
  return out
}

/**
 * The room's triangle budget, shared by every model it draws. Floor
 * devices spend first (their layer reports what it spent); racked devices
 * share what is left, biggest on screen first, across every rack. Each
 * rack posts its devices' wants and reads back its devices' levels;
 * listeners hear only when a level changes.
 */
export interface ModelBudget {
  /** What the floor devices drew (triangles). */
  setFloor: (spent: number) => void
  /** A rack's wants, replacing its last ones; [] withdraws them. */
  setWants: (owner: string, wants: readonly ModelWant[]) => void
  /** A rack's devices' levels as one string (`id=level,…`, sorted) - a
   * snapshot that only changes when they do. */
  ownerKey: (owner: string) => string
  levelOf: (id: string) => RackModelLevel
  /** The racked devices drawn with a model now, sorted, comma-joined - the
   * room asks for their LEDs. */
  drawnKey: () => string
  subscribe: (fn: () => void) => () => void
}

export function createModelBudget(total: number, limit: number): ModelBudget {
  let floor = 0
  const wants = new Map<string, readonly ModelWant[]>()
  let levels = new Map<string, RackModelLevel>()
  let keys = new Map<string, string>()
  let drawn = ""
  const listeners = new Set<() => void>()

  const recompute = () => {
    const all: ModelWant[] = []
    for (const list of wants.values()) all.push(...list)
    levels = allocateModels(all, Math.max(0, total - floor), limit)
    const nextKeys = new Map<string, string>()
    for (const [owner, list] of wants) {
      nextKeys.set(
        owner,
        list
          .map((w) => `${w.id}=${levels.get(w.id) ?? "box"}`)
          .sort()
          .join(",")
      )
    }
    const nextDrawn = [...levels]
      .filter(([, l]) => l !== "box")
      .map(([id]) => id)
      .sort()
      .join(",")
    let changed = nextDrawn !== drawn || nextKeys.size !== keys.size
    if (!changed)
      for (const [o, k] of nextKeys)
        if (keys.get(o) !== k) {
          changed = true
          break
        }
    keys = nextKeys
    drawn = nextDrawn
    if (changed) listeners.forEach((fn) => fn())
  }

  return {
    setFloor(spent) {
      if (spent === floor) return
      floor = spent
      recompute()
    },
    setWants(owner, list) {
      if (list.length === 0) {
        if (!wants.has(owner)) return
        wants.delete(owner)
      } else {
        wants.set(owner, list)
      }
      recompute()
    },
    ownerKey: (owner) => keys.get(owner) ?? "",
    levelOf: (id) => levels.get(id) ?? "box",
    drawnKey: () => drawn,
    subscribe(fn) {
      listeners.add(fn)
      return () => {
        listeners.delete(fn)
      }
    },
  }
}

/** `id=level,…` (an `ownerKey`) back into a map. */
export function parseLevels(key: string): Map<string, RackModelLevel> {
  const out = new Map<string, RackModelLevel>()
  if (!key) return out
  for (const part of key.split(",")) {
    const i = part.lastIndexOf("=")
    out.set(part.slice(0, i), part.slice(i + 1) as RackModelLevel)
  }
  return out
}

/** Devices drawing the same far copy with the same parts and covers are
 * one instanced group: what tells two of them apart. */
export function instanceGroupKey(
  chassisUrl: string,
  parts: readonly { bay: string; url: string }[],
  bays:
    readonly { name: string; installed: boolean; covered_by?: string }[] | null,
  emptyMode: string
): string {
  return [
    chassisUrl,
    parts.map((p) => `${p.bay}\u0001${p.url}`).join("\u0002"),
    bays
      ? bays
          .map(
            (b) =>
              `${b.name}\u0001${b.installed ? 1 : 0}\u0001${b.covered_by ?? ""}`
          )
          .join("\u0002")
      : "-",
    emptyMode,
  ].join("\u0000")
}
