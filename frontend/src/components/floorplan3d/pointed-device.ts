import { useEffect, useState } from "react"
import type { RefObject } from "react"
import * as THREE from "three"
import { useThree } from "@react-three/fiber"

/** How long the pointer rests on another device before the fade (ms). */
const REST_MS = 140

/**
 * The device whose front the pointer rests on, seen through whatever hangs
 * in front of it - found from the pointer itself, so the cords and ports
 * between them do not matter. Null with a button down (the camera turns).
 */
export function usePointedDevice(
  ref: RefObject<THREE.Object3D | null>,
  devices: readonly { id: string; box: THREE.Box3 }[]
): string | null {
  const canvas = useThree((s) => s.gl.domElement)
  const get = useThree((s) => s.get)
  const [pointed, setPointed] = useState<string | null>(null)
  useEffect(
    () => watchPointer(canvas, { ref, devices, get, set: setPointed }),
    [canvas, get, ref, devices]
  )
  return pointed
}

interface PointedRack {
  ref: RefObject<THREE.Object3D | null>
  devices: readonly { id: string; box: THREE.Box3 }[]
  get: () => { camera: THREE.Camera }
  set: (deviceId: string | null) => void
}

/** What still counts as the front plane (m). */
const FRONT_EPS = 1e-4

const watched = new WeakMap<
  HTMLElement,
  { racks: Set<PointedRack>; stop: () => void }
>()

/** One watch per canvas over all its racks, so the pointer rests on one
 * device of the nearest rack and not on those behind it too. */
export function watchPointer(el: HTMLElement, rack: PointedRack): () => void {
  let w = watched.get(el)
  if (!w) watched.set(el, (w = startWatch(el)))
  const { racks, stop } = w
  racks.add(rack)
  return () => {
    racks.delete(rack)
    if (racks.size) return
    stop()
    watched.delete(el)
  }
}

function startWatch(el: HTMLElement) {
  const racks = new Set<PointedRack>()
  const caster = new THREE.Raycaster()
  const ray = new THREE.Ray()
  const at = new THREE.Vector2()
  const inverse = new THREE.Matrix4()
  const hit = new THREE.Vector3()
  let next = ""
  let timer = 0
  const want = (rack: PointedRack | null, id: string | null) => {
    if ((id ?? "") === next) return
    next = id ?? ""
    window.clearTimeout(timer)
    timer = window.setTimeout(
      () => racks.forEach((r) => r.set(r === rack ? id : null)),
      REST_MS
    )
  }
  const move = (e: PointerEvent) => {
    if (e.buttons) return
    const r = el.getBoundingClientRect()
    at.set(
      ((e.clientX - r.left) / r.width) * 2 - 1,
      1 - ((e.clientY - r.top) / r.height) * 2
    )
    let id: string | null = null
    let on: PointedRack | null = null
    let best = Infinity
    for (const rack of racks) {
      const group = rack.ref.current
      if (!group) continue
      caster.setFromCamera(at, rack.get().camera)
      ray
        .copy(caster.ray)
        .applyMatrix4(inverse.copy(group.matrixWorld).invert())
      // Only looking at the front.
      if (ray.direction.z <= 0) continue
      for (const d of rack.devices) {
        if (!ray.intersectBox(d.box, hit)) continue
        // In through its front, not its side or lid.
        if (hit.z > d.box.min.z + FRONT_EPS) continue
        const far = hit.distanceTo(ray.origin)
        if (far >= best) continue
        best = far
        id = d.id
        on = rack
      }
    }
    want(on, id)
  }
  const leave = () => want(null, null)
  el.addEventListener("pointermove", move)
  el.addEventListener("pointerleave", leave)
  return {
    racks,
    stop: () => {
      window.clearTimeout(timer)
      el.removeEventListener("pointermove", move)
      el.removeEventListener("pointerleave", leave)
    },
  }
}
