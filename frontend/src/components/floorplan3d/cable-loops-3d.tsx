import {
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react"
import { useFrame, useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import * as THREE from "three"

import { CableHoverCard } from "./cable-hover-card"
import { prefersReducedMotion } from "./camera-motion"
import {
  buildLoopMesh,
  loopBoxes,
  loopGroups,
  loopLevel,
  loopLook,
} from "./loop-mesh"
import type { LoopLevel, LoopTube } from "./loop-mesh"
import { CordFadeContext } from "./cord-fade"
import { CORD_SURFACE } from "./cord-mesh"
import { pickCord } from "./cord-pick"
import type { FadedHit } from "./port-pick"
import { deviceBoxM, rackFootprintM } from "./world"
import type { SceneRack } from "./world"
import type { Vec3 } from "./way-geometry"

/**
 * A rack's patch cords as hanging loops (docs/architecture/racks.md →
 * Natural cables), in the rack group's frame: one mesh, one or two draws.
 * The cords in front of a device fade while the pointer rests on it or it
 * is selected, so its ports and lamps can be read; the cord under the
 * pointer stays. Hover names a cord, a click picks it.
 */

/** Faded in front of a device. */
const FADE_OPACITY = 0.14
/** The selected port's cord while the ports come first: a little more. */
export const FOLLOW_OPACITY = 0.42

/** A press that moved further is no click (px). */
const DRAG_PX = 4

const noSubscribe = () => () => {}
const nothing = () => null
/** How long the pointer rests on another device before the fade (ms). */
const REST_MS = 140
/** How fast it fades (per second). */
const FADE_RATE = 6

export function RackLoops({
  rack,
  tubes,
  all,
  lit,
  portsFirst,
  followed,
  selectedDevice,
  onPick,
}: {
  rack: SceneRack
  tubes: readonly LoopTube[]
  /** Every cord see-through at this opacity (Ghost, a lit cable). */
  all: number | null
  /** The cable the trace draws lit: its plugs stay. */
  lit: string | null
  /** The ports come first (Pluggables: Ghost): every cord is faded. */
  portsFirst: boolean
  /** Then the selected port's cord, faded less. */
  followed: string | null
  selectedDevice: string | null
  onPick: (cableId: string) => void
}) {
  const invalidate = useThree((s) => s.invalidate)
  const get = useThree((s) => s.get)
  const ref = useRef<THREE.Mesh>(null)
  const [level, setLevel] = useState<LoopLevel>("fine")
  const built = useMemo(() => buildLoopMesh(tubes, level), [tubes, level])
  useEffect(() => () => built?.geometry.dispose(), [built])
  const boxes = useMemo(() => loopBoxes(tubes), [tubes])
  const [hover, setHover] = useState<{ index: number; at: Vec3 } | null>(null)
  // The cord that has the pointer, for the next pick: it keeps the pointer
  // until that is clearly elsewhere (cord-pick). `firm`: it had it before
  // it faded, so a port behind it does not take the pointer away.
  const held = useRef<{ index: number; firm: boolean } | null>(null)
  const letGo = () => {
    held.current = null
    document.body.style.cursor = ""
    setHover(null)
  }
  useEffect(() => {
    held.current = null
    setHover(null)
  }, [tubes])

  const materials = useMemo(
    () => [
      new THREE.MeshStandardMaterial({
        vertexColors: true,
        ...CORD_SURFACE,
      }),
      new THREE.MeshStandardMaterial({
        vertexColors: true,
        ...CORD_SURFACE,
        transparent: true,
        depthWrite: false,
      }),
      new THREE.MeshStandardMaterial({
        vertexColors: true,
        ...CORD_SURFACE,
        transparent: true,
        opacity: FOLLOW_OPACITY,
        depthWrite: false,
      }),
    ],
    []
  )
  useEffect(() => () => materials.forEach((m) => m.dispose()), [materials])
  const fade = useContext(CordFadeContext)
  const atPort = useSyncExternalStore(
    fade?.subscribe ?? noSubscribe,
    fade ? () => fade.pointed : nothing,
    nothing
  )

  // ── the device they fade in front of ─────────────────────────────────
  const devices = useMemo(() => frontBoxes(rack), [rack])
  const pointed = usePointedDevice(ref, devices)
  const wanted = pointed ?? selectedDevice
  // Kept until its cords are solid again.
  const [front, setFront] = useState<string | null>(null)
  useEffect(() => {
    if (wanted) setFront(wanted)
    invalidate()
  }, [wanted, invalidate])
  const covering = useMemo(() => {
    const box = devices.find((d) => d.id === front)?.box
    const out = new Set<string>()
    if (box)
      tubes.forEach((t, i) => {
        const b = boxes[i]
        if (
          b.max.x > box.min.x &&
          b.min.x < box.max.x &&
          b.max.y > box.min.y &&
          b.min.y < box.max.y
        )
          out.add(t.cableId)
      })
    return out
  }, [devices, front, tubes, boxes])

  const hovered = hover ? (tubes[hover.index] as LoopTube | undefined) : null
  const through = all ?? (portsFirst ? FADE_OPACITY : null)
  const looks = useMemo(() => {
    const focus = {
      all: through != null,
      covering,
      stay: [hovered?.cableId, atPort],
      followed,
    }
    return new Map(tubes.map((t) => [t.cableId, loopLook(t.cableId, focus)]))
  }, [tubes, through, covering, hovered?.cableId, atPort, followed])
  useLayoutEffect(() => {
    const g = built?.geometry
    if (!g) return
    g.clearGroups()
    for (const r of loopGroups(built.ranges, (id) => looks.get(id) ?? 0))
      g.addGroup(r.start, r.count, r.material)
    invalidate()
  }, [built, looks, invalidate])
  // Their plugs fade with them; under Ghost alone the plugs stay.
  const ghostOnly = all != null && lit == null
  useEffect(() => {
    const ends = new Set<string>()
    if (!ghostOnly)
      for (const t of tubes)
        if (looks.get(t.cableId) === 1 && t.cableId !== lit)
          for (const e of t.cord.ends) ends.add(`${e.device}|${e.port}`)
    fade?.set("loops", ends)
    invalidate()
  }, [fade, tubes, looks, ghostOnly, lit, invalidate])
  useEffect(() => () => fade?.set("loops", new Set()), [fade])

  const opacity = useRef(1)
  const near = useMemo(
    () => ({
      inverse: new THREE.Matrix4(),
      eye: new THREE.Vector3(),
      seen: new THREE.Matrix4(),
    }),
    []
  )
  useFrame(({ camera, size, gl }, dt) => {
    const mesh = ref.current
    // The camera moved: what is under the pointer is known at its next move.
    if (!near.seen.equals(camera.matrixWorld)) {
      near.seen.copy(camera.matrixWorld)
      if (held.current) letGo()
    }
    if (mesh) {
      // From the nearest cord, so a close look at one end is fine too.
      const eye = near.eye
        .setFromMatrixPosition(camera.matrixWorld)
        .applyMatrix4(near.inverse.copy(mesh.matrixWorld).invert())
      const far = boxes.reduce(
        (m, b) => Math.min(m, b.distanceToPoint(eye)),
        Infinity
      )
      const high = size.height * gl.getPixelRatio()
      const pxPerM =
        camera instanceof THREE.PerspectiveCamera
          ? high /
            (2 * Math.max(far, 0.01) * Math.tan((camera.fov * Math.PI) / 360))
          : (high * camera.zoom) / size.height
      setLevel(loopLevel(pxPerM, level))
    }
    const to = through ?? (wanted ? FADE_OPACITY : 1)
    const was = opacity.current
    if (through != null || prefersReducedMotion()) opacity.current = to
    else {
      const step = Math.min(dt, 1 / 30) * FADE_RATE
      opacity.current +=
        Math.sign(to - opacity.current) *
        Math.min(step, Math.abs(to - opacity.current))
    }
    materials[1].opacity = opacity.current
    if (fade) fade.level = opacity.current
    // One frame more after the last step: the plugs follow it.
    if (opacity.current !== was) invalidate()
    else if (front && !wanted && through == null) setFront(null)
  })

  const raycast = useMemo(() => {
    const inverse = new THREE.Matrix4()
    const ray = new THREE.Ray()
    return function (
      this: THREE.Mesh,
      caster: THREE.Raycaster,
      hits: THREE.Intersection[]
    ) {
      ray.copy(caster.ray).applyMatrix4(inverse.copy(this.matrixWorld).invert())
      const { camera, size } = get()
      const pixel =
        camera instanceof THREE.PerspectiveCamera
          ? (2 * Math.tan((camera.fov * Math.PI) / 360)) / size.height
          : 0
      const now = held.current
      const got = pickCord(tubes, boxes, ray, pixel, now?.index ?? null)
      if (!got) return
      const point = ray
        .at(got.distance, new THREE.Vector3())
        .applyMatrix4(this.matrixWorld)
      const hit: FadedHit = {
        distance: point.distanceTo(caster.ray.origin),
        point,
        object: this,
        instanceId: got.index,
        // Also one that stays: it must not take the port it is held by.
        // Nor does one the pointer is only near.
        fadedCord:
          !got.direct ||
          (!(now?.firm && now.index === got.index) &&
            (through != null || covering.has(tubes[got.index].cableId))),
      }
      hits.push(hit)
    }
  }, [tubes, boxes, covering, through, get])

  // The cursor is the page's: never leave it a pointer after unmount.
  useEffect(
    () => () => {
      document.body.style.cursor = ""
    },
    []
  )
  if (!built) return null
  return (
    <>
      <mesh
        ref={ref}
        geometry={built.geometry}
        material={materials}
        raycast={raycast}
        castShadow={through == null}
        receiveShadow
        onClick={(e: ThreeEvent<MouseEvent>) => {
          if (e.instanceId == null) return
          e.stopPropagation()
          // The end of a turn of the camera, not a click.
          if (e.delta > DRAG_PX) return
          onPick(tubes[e.instanceId].cableId)
        }}
        onPointerMove={(e: ThreeEvent<PointerEvent>) => {
          const index = e.instanceId
          if (index == null) return
          e.stopPropagation()
          if (e.nativeEvent.buttons) {
            letGo()
            return
          }
          if (held.current?.index !== index)
            held.current = {
              index,
              firm: !(
                e.intersections.find((h) => h.object === ref.current) as
                  FadedHit | undefined
              )?.fadedCord,
            }
          document.body.style.cursor = "pointer"
          if (hover?.index === index) return
          const p = e.object.worldToLocal(e.point.clone())
          setHover({ index, at: [p.x, p.y, p.z] })
        }}
        onPointerOut={letGo}
      />
      {hovered && hover && (
        <CableHoverCard
          at={hover.at}
          label={hovered.cord.label}
          ports={hovered.cord.ends.map((e) => e.port)}
        />
      )}
    </>
  )
}

/** The racked devices' boxes (rack frame), to find the one behind a cord. */
function frontBoxes(rack: SceneRack): { id: string; box: THREE.Box3 }[] {
  const { width, depth } = rackFootprintM(rack)
  return rack.devices
    .filter((d) => d.position != null && !d.mount && d.face !== "rear")
    .map((d) => {
      const b = deviceBoxM(rack, d, width, depth)
      return {
        id: d.id,
        box: new THREE.Box3(
          new THREE.Vector3(b.dx - b.dw / 2, b.y, b.dz - b.dd / 2),
          new THREE.Vector3(b.dx + b.dw / 2, b.y + b.h, b.dz + b.dd / 2)
        ),
      }
    })
}

/**
 * The device whose front the pointer rests on, seen through whatever hangs
 * in front of it - found from the pointer itself, so the cords and ports
 * between them do not matter. Null with a button down (the camera turns).
 */
function usePointedDevice(
  ref: React.RefObject<THREE.Object3D | null>,
  devices: readonly { id: string; box: THREE.Box3 }[]
): string | null {
  const gl = useThree((s) => s.gl)
  const get = useThree((s) => s.get)
  const [pointed, setPointed] = useState<string | null>(null)
  useEffect(() => {
    const el = gl.domElement
    const caster = new THREE.Raycaster()
    const at = new THREE.Vector2()
    const inverse = new THREE.Matrix4()
    const hit = new THREE.Vector3()
    let next: string | null = null
    let timer = 0
    const want = (id: string | null) => {
      if (id === next) return
      next = id
      window.clearTimeout(timer)
      timer = window.setTimeout(() => setPointed(id), REST_MS)
    }
    const move = (e: PointerEvent) => {
      const group = ref.current
      if (!group || e.buttons) return
      const r = el.getBoundingClientRect()
      at.set(
        ((e.clientX - r.left) / r.width) * 2 - 1,
        1 - ((e.clientY - r.top) / r.height) * 2
      )
      caster.setFromCamera(at, get().camera)
      const ray = caster.ray.applyMatrix4(
        inverse.copy(group.matrixWorld).invert()
      )
      let id: string | null = null
      let best = Infinity
      // Only looking at the front.
      if (ray.direction.z > 0)
        for (const d of devices) {
          if (!ray.intersectBox(d.box, hit)) continue
          const far = hit.distanceTo(ray.origin)
          if (far < best) {
            best = far
            id = d.id
          }
        }
      want(id)
    }
    const leave = () => want(null)
    el.addEventListener("pointermove", move)
    el.addEventListener("pointerleave", leave)
    return () => {
      window.clearTimeout(timer)
      el.removeEventListener("pointermove", move)
      el.removeEventListener("pointerleave", leave)
    }
  }, [gl, get, ref, devices])
  return pointed
}
