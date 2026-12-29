import { createContext } from "react"
import type * as THREE from "three"

/**
 * Which cords a rack's 3D view draws see-through (cable-ways-3d,
 * cable-loops-3d), for the plugs at their ends (port-plugs): a plug fades
 * with its cord, at the same opacity. And the cable at the port under the
 * pointer (device-model-port-markers), which stays while the others fade.
 */
export class CordFadeStore {
  private parts = new Map<string, ReadonlySet<string>>()
  private pointedId: string | null = null
  private listeners = new Set<() => void>()
  /** The cords' opacity now. */
  level = 1

  subscribe = (fn: () => void) => {
    this.listeners.add(fn)
    return () => {
      this.listeners.delete(fn)
    }
  }

  private bump() {
    this.listeners.forEach((fn) => fn())
  }

  /** What one layer fades: the `device|port` of its cords' ends. */
  set(layer: string, ends: ReadonlySet<string>) {
    const was = this.parts.get(layer)
    if (!was?.size && !ends.size) return
    if (was && was.size === ends.size && [...ends].every((e) => was.has(e)))
      return
    this.parts.set(layer, ends)
    this.bump()
  }

  /** One device's ports with a faded cord, as one text that changes only
   * with them ("" for none). */
  ports(deviceId: string): string {
    const start = `${deviceId}|`
    const out = new Set<string>()
    for (const ends of this.parts.values())
      for (const e of ends)
        if (e.startsWith(start)) out.add(e.slice(start.length))
    return [...out].sort().join("\u0000")
  }

  get pointed(): string | null {
    return this.pointedId
  }

  /** The cable at the port under the pointer, or null. */
  point(cableId: string | null) {
    if (cableId === this.pointedId) return
    this.pointedId = cableId
    this.bump()
  }
}

/** Only a rack's own view gives one. */
export const CordFadeContext = createContext<CordFadeStore | null>(null)

/** Faded copies of the plugs' materials, per source (freed with it). */
const clones = new WeakMap<THREE.Material, THREE.Material>()

/** `mat` see-through, its colours kept; port-plugs sets its opacity. */
export function fadedMaterialOf(mat: THREE.Material): THREE.Material {
  let m = clones.get(mat)
  if (!m) {
    m = mat.clone()
    m.transparent = true
    m.depthWrite = false
    clones.set(mat, m)
  }
  return m
}
