import { useEffect, useMemo, useRef } from "react"
import { useFrame, useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import * as THREE from "three"

import type { FloorPlanTile } from "@/lib/api"
import {
  AIM_FIELD,
  cameraPose,
  jointAngle,
} from "@/components/floorplan/camera-pose"
import type { JointPose } from "@/components/floorplan/camera-pose"
import {
  frameTile,
  lensesOf,
  tileFov,
} from "@/components/floorplan/camera-view"
import type { CameraView } from "@/components/floorplan/camera-view"
import { tileHasFov } from "@/components/floorplan/canvas-geometry"
import {
  dragMounted,
  dragPole,
  heightOn,
  onLevel,
} from "@/components/floorplan/mount-drag"
import type { DragRoom, Ray3 } from "@/components/floorplan/mount-drag"
import { mountBody, mountFrame } from "@/components/floorplan/mount-frame"
import { hasPole, isMounted } from "@/components/floorplan/mounting"
import type { Pt } from "@/components/floorplan/shapes"
import {
  add,
  cross,
  dot,
  scale,
  sub,
  turned,
  unit,
} from "@/components/floorplan/vec"
import type { Vec3 } from "@/components/floorplan/vec"

import type { RigControls } from "./camera-rig"
import type { ViewControl } from "./view-control"
import { cellM } from "./world"
import type { ScenePayload } from "./world"

/**
 * The handles of the selected object in Edit: a camera's turn and tilt at
 * the camera and its reach where its view ends, a hanging device's own body
 * to drag it along what it hangs on, and the end of its pole. Loaded when
 * Edit is switched on (scene.tsx), so View costs nothing.
 */

const BLUE = "#3b82f6"
const RAD = Math.PI / 180
/** Handles are this far from what they turn, for an eye 1 m away (m). */
const ARM = 0.13
const ARM_MIN = 0.22
const ARM_MAX = 1.4
/** The farthest reach a handle sets (cells); the slider's own limit. */
const REACH_MAX = 200
const SLOP_PX = 4

const SPHERE = new THREE.SphereGeometry(1, 20, 14)
const CONE = new THREE.ConeGeometry(1, 2, 16)

export interface EditHandlesProps {
  view: ViewControl
  scene: ScenePayload
  /** The selected tile, as the draft has it. */
  tile: FloorPlanTile
  layoutMode: string
  /** The cameras' views on show; the selected one's own are read. */
  views: readonly CameraView[]
  onPatch: (patch: Partial<FloorPlanTile>) => void
  onStart: () => void
  onEnd: () => void
  onCancel: () => void
}

type Drag = (ray: Ray3, alt: boolean) => Partial<FloorPlanTile> | null

/** Starts a drag that the view does not follow: one undo step, given up
 * with Escape. */
function useHandleDrag({
  onPatch,
  onStart,
  onEnd,
  onCancel,
  view,
}: Pick<
  EditHandlesProps,
  "onPatch" | "onStart" | "onEnd" | "onCancel" | "view"
>) {
  const get = useThree((s) => s.get)
  const stop = useRef<(() => void) | null>(null)
  const cb = useRef({ onPatch, onStart, onEnd, onCancel })
  cb.current = { onPatch, onStart, onEnd, onCancel }
  useEffect(() => () => stop.current?.(), [])
  return (e: ThreeEvent<PointerEvent>, drag: Drag) => {
    if (e.nativeEvent.button !== 0 || stop.current) return
    e.stopPropagation()
    const { camera, gl, controls } = get()
    const rig = controls as unknown as RigControls | null
    if (rig) rig.enabled = false
    const from = [e.nativeEvent.clientX, e.nativeEvent.clientY]
    let moving = false
    let frame = 0
    const caster = new THREE.Raycaster()
    const apply = (x: number, y: number, alt: boolean) => {
      const r = gl.domElement.getBoundingClientRect()
      caster.setFromCamera(
        new THREE.Vector2(
          ((x - r.left) / r.width) * 2 - 1,
          1 - ((y - r.top) / r.height) * 2
        ),
        camera
      )
      const patch = drag(
        {
          o: caster.ray.origin.toArray(),
          d: caster.ray.direction.toArray(),
        },
        alt
      )
      if (patch) cb.current.onPatch(patch)
    }
    const onMove = (ev: PointerEvent) => {
      if (!moving) {
        if (Math.hypot(ev.clientX - from[0], ev.clientY - from[1]) < SLOP_PX)
          return
        moving = true
        cb.current.onStart()
      }
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() =>
        apply(ev.clientX, ev.clientY, ev.altKey)
      )
    }
    const finish = () => {
      cancelAnimationFrame(frame)
      window.removeEventListener("pointermove", onMove)
      window.removeEventListener("pointerup", onUp)
      window.removeEventListener("pointercancel", onGiveUp)
      if (view.letGo === onGiveUp) view.letGo = null
      if (rig) rig.enabled = true
      stop.current = null
    }
    const onUp = (ev: PointerEvent) => {
      if (moving) {
        apply(ev.clientX, ev.clientY, ev.altKey)
        cb.current.onEnd()
      }
      finish()
    }
    const onGiveUp = () => {
      if (moving) cb.current.onCancel()
      finish()
    }
    // Escape is the drag's while it runs (escape.ts).
    view.letGo = onGiveUp
    stop.current = onGiveUp
    window.addEventListener("pointermove", onMove)
    window.addEventListener("pointerup", onUp)
    window.addEventListener("pointercancel", onGiveUp)
  }
}

/** A group whose content is drawn the same size on screen wherever the eye
 * is, within limits: `fit` gets the length of a handle's arm (m). */
function useArm(at: Vec3) {
  const ref = useRef<THREE.Group>(null)
  const p = useMemo(() => new THREE.Vector3(...at), [at])
  useFrame(({ camera }) => {
    const g = ref.current
    if (!g) return
    const k = Math.max(
      ARM_MIN,
      Math.min(ARM_MAX, camera.position.distanceTo(p) * ARM)
    )
    if (Math.abs(g.scale.x - k) > 1e-3) g.scale.setScalar(k)
  })
  return ref
}

const noRaycast = () => null

/** Takes the pointer and is not there otherwise: see-through, so that the
 * camera zooms to what is behind it (camera-rig `pick`). */
const HitMaterial = () => (
  <meshBasicMaterial
    transparent
    opacity={0}
    colorWrite={false}
    depthWrite={false}
  />
)

/** The one look of a handle: a blue ball in a white rim, over everything. */
function Knob({
  at,
  size = 0.065,
  label,
  shape = "ball",
  up,
  onDown,
}: {
  at: Vec3
  size?: number
  label: string
  shape?: "ball" | "arrow"
  /** The way an arrow points. */
  up?: Vec3
  onDown: (e: ThreeEvent<PointerEvent>) => void
}) {
  const geometry = shape === "arrow" ? CONE : SPHERE
  const turn = useMemo(
    () =>
      new THREE.Quaternion().setFromUnitVectors(
        new THREE.Vector3(0, 1, 0),
        new THREE.Vector3(...(up ?? [0, 1, 0]))
      ),
    [up]
  )
  return (
    <group position={at} quaternion={turn} name={label}>
      <mesh
        geometry={geometry}
        scale={size * 1.3}
        renderOrder={21}
        raycast={noRaycast}
      >
        <meshBasicMaterial
          color="#ffffff"
          depthTest={false}
          transparent
          toneMapped={false}
        />
      </mesh>
      <mesh
        geometry={geometry}
        scale={size}
        renderOrder={22}
        raycast={noRaycast}
      >
        <meshBasicMaterial
          color={BLUE}
          depthTest={false}
          transparent
          toneMapped={false}
        />
      </mesh>
      {/* Easier to take hold of than it looks. */}
      <mesh
        geometry={SPHERE}
        scale={size * 2}
        onPointerDown={onDown}
        onClick={(e) => e.stopPropagation()}
        onPointerOver={(e) => {
          e.stopPropagation()
          document.body.style.cursor = "grab"
        }}
        onPointerOut={() => {
          document.body.style.cursor = ""
        }}
      >
        <HitMaterial />
      </mesh>
    </group>
  )
}

/** A thin line through points, over everything. */
function Line({ points }: { points: Vec3[] }) {
  const geometry = useMemo(
    () =>
      new THREE.BufferGeometry().setFromPoints(
        points.map((p) => new THREE.Vector3(...p))
      ),
    [points]
  )
  useEffect(() => () => geometry.dispose(), [geometry])
  const line = useMemo(
    () =>
      new THREE.Line(
        geometry,
        new THREE.LineBasicMaterial({
          color: BLUE,
          depthTest: false,
          transparent: true,
          opacity: 0.8,
          toneMapped: false,
        })
      ),
    [geometry]
  )
  line.renderOrder = 20
  line.raycast = () => null
  return <primitive object={line} />
}

/** The part of `v` across the axis, or null when it lies along it. */
function across(v: Vec3, axis: Vec3): Vec3 | null {
  const p = add(v, axis, -dot(v, axis))
  return Math.hypot(...p) > 0.05 ? unit(p) : null
}

/** Where a ray meets the plane across `axis` through `at`, as a direction
 * from `at`. */
function around(ray: Ray3, at: Vec3, axis: Vec3): Vec3 | null {
  const den = dot(ray.d, axis)
  if (Math.abs(den) < 1e-3) return null
  const t = dot(sub(at, ray.o), axis) / den
  if (t <= 0) return null
  const v = sub(add(ray.o, ray.d, t), at)
  return Math.hypot(...v) > 1e-4 ? unit(v) : null
}

/** Degrees from `a` to `b` about the axis, right-handed. */
const degrees = (a: Vec3, b: Vec3, axis: Vec3) =>
  Math.atan2(dot(cross(a, b), axis), dot(a, b)) / RAD

/** A knob on an arc: `deg` within `min`..`max` about an axis. */
function TurnHandle({
  at,
  axis,
  dir,
  deg,
  min,
  max,
  endless,
  radius = 1,
  label,
  onTurn,
  drag,
}: {
  at: Vec3
  axis: Vec3
  /** Where the knob is: what it turns looks this way. */
  dir: Vec3
  deg: number
  min: number
  max: number
  endless: boolean
  radius?: number
  label: string
  onTurn: (deg: number) => Partial<FloorPlanTile>
  drag: ReturnType<typeof useHandleDrag>
}) {
  const ref = useArm(at)
  const arc = useMemo(() => {
    const [lo, hi] = endless || max - min >= 360 ? [-180, 180] : [min, max]
    const n = Math.max(2, Math.ceil((hi - lo) / 5))
    return Array.from({ length: n + 1 }, (_, i) =>
      scale(turned(dir, axis, (lo + ((hi - lo) * i) / n - deg) * RAD), radius)
    )
  }, [dir, axis, deg, min, max, endless, radius])
  return (
    <group ref={ref} position={at}>
      <Line points={arc} />
      <Knob
        at={scale(dir, radius)}
        label={label}
        onDown={(e) => {
          let last: Vec3 | null = null
          let now = deg
          drag(e, (ray) => {
            const to = around(ray, at, axis)
            if (!to) return null
            // Step by step, so a turn past half round goes on turning.
            now += degrees(last ?? dir, to, axis)
            last = to
            return onTurn(now)
          })
        }}
      />
    </group>
  )
}

/** The farthest a line from `o` along `th` crosses an outline, or null. */
function farthest(o: Pt, th: number, outline: readonly Pt[]): number | null {
  const [dx, dy] = [Math.cos(th), Math.sin(th)]
  let best: number | null = null
  for (let i = 0; i < outline.length; i++) {
    const a = outline[i]
    const b = outline[(i + 1) % outline.length]
    const [ex, ey] = [b[0] - a[0], b[1] - a[1]]
    const den = dx * ey - dy * ex
    if (Math.abs(den) < 1e-12) continue
    const [ox, oy] = [a[0] - o[0], a[1] - o[1]]
    const t = (ox * ey - oy * ex) / den
    const s = (ox * dy - oy * dx) / den
    if (t > 1e-6 && s >= -1e-6 && s <= 1 + 1e-6 && (best == null || t > best))
      best = t
  }
  return best
}

const LABEL = { pan: "Turn", tilt: "Tilt", roll: "Rotate" } as const

function JointHandle({
  j,
  look,
  up,
  drag,
}: {
  j: JointPose
  look: Vec3
  up: Vec3
  drag: ReturnType<typeof useHandleDrag>
}) {
  const dir = across(look, j.axis) ?? across(up, j.axis)
  if (!dir) return null
  return (
    <TurnHandle
      at={j.at}
      axis={j.axis}
      dir={dir}
      deg={j.deg}
      min={j.joint.min}
      max={j.joint.max}
      endless={j.joint.endless}
      // The tilt well inside the turn: its knob never lies on the other's.
      radius={j.joint.name === "pan" ? 1 : 0.65}
      label={LABEL[j.joint.name]}
      onTurn={(deg) => ({
        [AIM_FIELD[j.joint.name]]: jointAngle(j.joint, deg),
      })}
      drag={drag}
    />
  )
}

const UP: Vec3 = [0, 1, 0]
const DOWN: Vec3 = [0, -1, 0]

export default function EditHandles({
  scene,
  tile,
  layoutMode,
  views,
  ...actions
}: EditHandlesProps) {
  const drag = useHandleDrag({
    ...actions,
    // A drag that stays where it was edits nothing.
    onPatch: (patch) => {
      const keys = Object.keys(patch) as (keyof FloorPlanTile)[]
      if (keys.some((k) => patch[k] !== tile[k])) actions.onPatch(patch)
    },
  })
  const { plan } = scene
  const c = cellM(plan)
  const room = useMemo(
    (): DragRoom => ({
      plan: { ...plan, layout_mode: layoutMode },
      walls: scene.walls,
      trays: scene.trays,
      raised_floors: scene.raised_floors,
    }),
    [plan, layoutMode, scene.walls, scene.trays, scene.raised_floors]
  )
  const at = useMemo(() => frameTile(tile), [tile])
  const spot = useMemo(() => mountFrame(room, at), [room, at])
  const camera = tileHasFov(tile) ? lensesOf(tile) : null
  const doc = tile.linked?.camera
  const posed = useMemo(
    () =>
      doc?.lenses.length
        ? cameraPose(room, at, { camera: doc, size_mm: tile.linked?.size_mm })
        : null,
    [room, at, doc, tile.linked?.size_mm]
  )
  const pose = camera ? posed : null
  const lens = pose?.lenses[0]
  const own = views.filter((v) => v.id === tile.id && v.polygon.length)
  const first = own.at(0)

  // Where the view ends on the floor, in the way it looks.
  const fov = tileFov(tile)
  const bearing = lens
    ? Math.hypot(lens.look[0], lens.look[2]) > 1e-3
      ? Math.atan2(lens.look[2], lens.look[0])
      : Math.atan2(lens.up[2], lens.up[0])
    : (fov.direction - 90) * RAD
  const far = first ? farthest(first.origin, bearing, first.polygon) : null

  // A cone set by hand turns level, at the camera.
  const byHand = tileHasFov(tile) && !camera && !!first && !first.ring
  const eye: Vec3 | null = byHand
    ? (posed?.lenses[0].eye ??
      spot?.at ?? [first.origin[0] * c, 0.05, first.origin[1] * c])
    : null

  return (
    <>
      {isMounted(tile) && spot && (
        <Body
          at={spot.at}
          radius={bodyRadius(scene, tile)}
          onDown={(e) => {
            // Held where it was taken: it does not jump to the pointer.
            const p: Vec3 = [e.point.x, e.point.y, e.point.z]
            const hold =
              tile.mount === "wall"
                ? ([
                    p[0] - spot.at[0],
                    p[1] - spot.at[1],
                    p[2] - spot.at[2],
                  ] as Vec3)
                : null
            const level = hold ? null : onLevel(rayOf(e), spot.at[1])
            const offset =
              hold ?? (level ? sub(level, spot.at) : ([0, 0, 0] as Vec3))
            drag(e, (ray, alt) =>
              dragMounted(room, at, ray, { offset, free: alt })
            )
          }}
        />
      )}
      {spot && hasPole(tile) && (
        <PoleHandle
          at={spot.at}
          onDown={(e) => {
            const y = heightOn(rayOf(e), spot.at)
            const grab = y == null ? 0 : y - spot.at[1]
            drag(e, (ray) => dragPole(room, at, ray, grab))
          }}
        />
      )}
      {lens &&
        pose.joints
          .filter((j) => j.joint.name !== "roll")
          .map((j) => (
            <JointHandle
              key={j.joint.name}
              j={j}
              look={lens.look}
              up={lens.up}
              drag={drag}
            />
          ))}
      {eye && (
        <TurnHandle
          at={eye}
          axis={DOWN}
          dir={[Math.cos(bearing), 0, Math.sin(bearing)]}
          deg={fov.direction}
          min={0}
          max={360}
          endless
          label="Direction"
          onTurn={(deg) => ({
            fov_direction: ((Math.round(deg) % 360) + 360) % 360,
          })}
          drag={drag}
        />
      )}
      {first && far != null && (
        <ReachHandle
          at={[
            (first.origin[0] + Math.cos(bearing) * far) * c,
            0.02,
            (first.origin[1] + Math.sin(bearing) * far) * c,
          ]}
          onDown={(e) =>
            drag(e, (ray) => {
              const p = onLevel(ray, 0)
              if (!p) return null
              const r =
                (p[0] / c - first.origin[0]) * Math.cos(bearing) +
                (p[2] / c - first.origin[1]) * Math.sin(bearing)
              return {
                fov_distance: Math.max(1, Math.min(REACH_MAX, Math.round(r))),
              }
            })
          }
        />
      )}
    </>
  )
}

const rayOf = (e: ThreeEvent<PointerEvent>): Ray3 => ({
  o: e.ray.origin.toArray(),
  d: e.ray.direction.toArray(),
})

function ReachHandle({
  at,
  onDown,
}: {
  at: Vec3
  onDown: (e: ThreeEvent<PointerEvent>) => void
}) {
  const ref = useArm(at)
  return (
    <group ref={ref} position={at}>
      <Knob at={[0, 0, 0]} label="Reach" onDown={onDown} />
    </group>
  )
}

/** Up and down beside the end of the pole, on the right as seen now, out of
 * the way of the turn's ring. */
function PoleHandle({
  at,
  onDown,
}: {
  at: Vec3
  onDown: (e: ThreeEvent<PointerEvent>) => void
}) {
  const ref = useArm(at)
  const side = useRef<THREE.Group>(null)
  useFrame(({ camera }) => {
    // The camera's right, over the floor.
    const m = camera.matrixWorld.elements
    if (side.current) side.current.rotation.y = Math.atan2(-m[2], m[0])
  })
  return (
    <group ref={ref} position={at}>
      <group ref={side}>
        <Line
          points={[
            [1.3, 0.16, 0],
            [1.3, -0.16, 0],
          ]}
        />
        <Knob
          at={[1.3, 0.2, 0]}
          up={UP}
          shape="arrow"
          size={0.055}
          label="Shorter pole"
          onDown={onDown}
        />
        <Knob
          at={[1.3, -0.2, 0]}
          up={DOWN}
          shape="arrow"
          size={0.055}
          label="Longer pole"
          onDown={onDown}
        />
      </group>
    </group>
  )
}

/** The hanging device itself, to drag. Drawn by its own layer; this is
 * only where the pointer takes hold. */
function Body({
  at,
  radius,
  onDown,
}: {
  at: Vec3
  /** The device's own, for one seen close (m). */
  radius: number
  onDown: (e: ThreeEvent<PointerEvent>) => void
}) {
  // From afar it stays large enough to take hold of.
  const ref = useArm(at)
  const mesh = (size: number) => (
    <mesh
      geometry={SPHERE}
      scale={size}
      name="Move"
      onPointerDown={onDown}
      onClick={(e) => e.stopPropagation()}
      onPointerOver={(e) => {
        e.stopPropagation()
        document.body.style.cursor = "move"
      }}
      onPointerOut={() => {
        document.body.style.cursor = ""
      }}
    >
      <HitMaterial />
    </mesh>
  )
  return (
    <>
      <group position={at}>{mesh(radius)}</group>
      <group ref={ref} position={at}>
        {mesh(0.3)}
      </group>
    </>
  )
}

/** About how far a hanging device reaches from its mounting (m). */
function bodyRadius(scene: ScenePayload, tile: FloorPlanTile): number {
  const own = scene.tiles.find((t) => t.id === tile.id)
  const size = mountBody(own ?? { has_fov: tileHasFov(tile) })
  return Math.min(0.4, Math.max(size.w, size.h, size.d) / 2 + 0.02)
}
