import * as THREE from "three"

import type { DrawnLoop } from "./cable-loops"
import { cordMesh } from "./cord-mesh"
import type { CordMesh, MeshCord } from "./cord-mesh"
import type { Vec3 } from "./way-geometry"

/**
 * The hanging cords of a rack as a mesh (cable-loops-3d): how round they are
 * drawn, which of them fade, and their boxes for the pointer test.
 */

/** The pieces of a cord: a step of some 9 degrees in its bends. */
export const LOOP_SEGMENTS = 40

/** How the cords are drawn, by their size on the screen. */
export type LoopLevel = "near" | "fine" | "coarse"
const LEVEL: Record<LoopLevel, { stride: number; sides: number }> = {
  near: { stride: 1, sides: 14 },
  fine: { stride: 1, sides: 8 },
  coarse: { stride: 2, sides: 5 },
}

/** A patch cord's thickness (m), to judge its size by. */
const CORD_M = 0.006
/** From how many pixels thick a cord is drawn at a level, and below how many
 * no more: apart, so it does not switch to and fro. */
const FROM_PX = { near: [9, 7.5], fine: [2.5, 2] } as const

/** The level for cords this many pixels per metre large. */
export function loopLevel(pxPerM: number, now: LoopLevel): LoopLevel {
  const px = CORD_M * pxPerM
  if (px >= FROM_PX.near[now === "near" ? 1 : 0]) return "near"
  return px >= FROM_PX.fine[now === "coarse" ? 0 : 1] ? "fine" : "coarse"
}

/** A cord to draw: a loop with its jackets. */
export interface LoopTube extends DrawnLoop {
  cableId: string
  /** The jackets side by side (one: a round cord). */
  jacket: { radius: number; pitch: number; count: number }
  /** How tight it may bend (m). */
  bend: number
  startUp: Vec3 | null
  endUp: Vec3 | null
  /** Drawn without its plug at the end: a fibre cord's jackets then leave
   * the port apart (m) and join a little further on. */
  apart: [number, number]
}

export function buildLoopMesh(
  tubes: readonly LoopTube[],
  level: LoopLevel
): CordMesh | null {
  return cordMesh(tubes.map(straight), LEVEL[level])
}

/** A loop's points are its round line already: its bend is not for them. */
const straight = ({ bend: _, ...t }: LoopTube): MeshCord => t

/** How a cord is drawn, and its material: solid, faded, or faded less (the
 * selected port's, while the ports come first). */
export type LoopLook = 0 | 1 | 2

/** What decides a cord's look (cable-loops-3d). */
export interface LoopFocus {
  /** Every cord is see-through (Ghost, a cable lit, the ports first). */
  all: boolean
  /** The cords in front of the pointed or selected device. */
  covering: ReadonlySet<string>
  /** The cords that stay: under the pointer, or at the port under it. */
  stay: readonly (string | null | undefined)[]
  /** Faded less than the rest. */
  followed: string | null
}

export function loopLook(cableId: string, f: LoopFocus): LoopLook {
  if (cableId === f.followed) return 2
  if (f.all) return 1
  return f.covering.has(cableId) && !f.stay.includes(cableId) ? 1 : 0
}

/** The cords' draw groups, neighbours of one look together. */
export function loopGroups(
  ranges: CordMesh["ranges"],
  look: (cableId: string) => LoopLook
): { start: number; count: number; material: LoopLook }[] {
  const out: { start: number; count: number; material: LoopLook }[] = []
  for (const r of ranges) {
    const material = look(r.cableId)
    const last = out[out.length - 1]
    if (out.length && last.material === material) last.count += r.count
    else out.push({ start: r.start, count: r.count, material })
  }
  return out
}

/** A cord's box, for the pointer test and for what it hangs in front of. */
export function loopBoxes(tubes: readonly DrawnLoop[]): THREE.Box3[] {
  const p = new THREE.Vector3()
  return tubes.map((t) => {
    const b = new THREE.Box3()
    for (const q of t.points) b.expandByPoint(p.set(q[0], q[1], q[2]))
    return b.expandByScalar(t.radius)
  })
}
