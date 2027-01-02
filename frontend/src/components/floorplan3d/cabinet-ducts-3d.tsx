import { useEffect, useLayoutEffect, useMemo, useRef } from "react"
import { useFrame, useThree } from "@react-three/fiber"
import * as THREE from "three"

import type { CabinetDuct } from "@/lib/api"
import { SLOT_PITCH_MM, ductRect } from "@/lib/plate-parts"
import type { PlateRect } from "@/lib/plate-parts"

import { CABINET_WALL_M, plateBoxOnM } from "./cabinet-geometry"
import type { Box3M, CabinetBoxM, PlateFrameM } from "./cabinet-geometry"
import {
  DUCT_BASE_MM,
  DUCT_LID_MM,
  DUCT_WALL_MM,
  ductFingers,
  holeFrameM,
} from "./cabinet-lay"
import type { HolePlace } from "./cabinet-lay"

// The wiring ducts on a cabinet's plate and the cable holes in its sides.

/** Grey PVC, the lid a shade lighter. */
const DUCT_COLOR = "#8f928b"
const LID_COLOR = "#a2a59e"
/** The foot of a slotted wall, under its slots. */
const FOOT_MM = 8
/** Under this many pixels from slot to slot the walls are drawn whole. */
const SLOT_PX = 3

/** The parts of a duct's wall left where no other duct meets it. */
function cut(
  length: number,
  skip: readonly (readonly [number, number])[]
): [number, number][] {
  const out: [number, number][] = []
  let at = 0
  for (const [a, b] of [...skip].sort((p, q) => p[0] - q[0])) {
    if (a > at + 0.1) out.push([at, Math.min(a, length)])
    at = Math.max(at, b)
  }
  if (at < length - 0.1) out.push([at, length])
  return out
}

/** The boxes of the ducts: near, with a finger between every two slots, far
 * with whole walls, and the lids. */
export function ductBoxes(
  frame: PlateFrameM,
  ducts: readonly CabinetDuct[]
): { near: Box3M[]; far: Box3M[]; lids: Box3M[] } {
  const near: Box3M[] = []
  const far: Box3M[] = []
  const lids: Box3M[] = []
  const rects = ducts.map(ductRect)
  ducts.forEach((d, i) => {
    const r = rects[i]
    const upright = d.orientation === "vertical"
    // Two that cross must not share a face.
    const lower = upright ? 0.3 : 0
    const top = d.depth_mm - lower
    const box = (
      [a, b]: readonly [number, number],
      [c, e]: readonly [number, number],
      [f, g]: readonly [number, number]
    ) =>
      plateBoxOnM(
        frame,
        upright
          ? { x: r.x + c, y: r.y + a, w: e - c, h: b - a }
          : { x: r.x + a, y: r.y + c, w: b - a, h: e - c },
        f,
        g
      )
    const whole = [0, d.length_mm] as const
    const base = box(whole, [0, d.width_mm], [0, DUCT_BASE_MM - lower])
    near.push(base)
    far.push(base)
    if (d.lid) lids.push(box(whole, [0, d.width_mm], [top - DUCT_LID_MM, top]))
    const high = d.lid ? top - DUCT_LID_MM : top
    for (const at of [0, d.width_mm - DUCT_WALL_MM]) {
      const wall: PlateRect = upright
        ? { x: r.x + at, y: r.y, w: DUCT_WALL_MM, h: r.h }
        : { x: r.x, y: r.y + at, w: r.w, h: DUCT_WALL_MM }
      // Open where another duct meets it.
      const skip = ducts.flatMap((o, k): [number, number][] => {
        const q = rects[k]
        if (o.orientation === d.orientation || !touches(wall, q)) return []
        return upright
          ? [[q.y - r.y, q.y + q.h - r.y]]
          : [[q.x - r.x, q.x + q.w - r.x]]
      })
      const across = [at, at + DUCT_WALL_MM] as const
      for (const part of cut(d.length_mm, skip)) {
        far.push(box(part, across, [DUCT_BASE_MM, high]))
        near.push(box(part, across, [DUCT_BASE_MM, d.slotted ? FOOT_MM : high]))
      }
      if (d.slotted)
        for (const finger of ductFingers(d.length_mm, skip))
          near.push(box(finger, across, [FOOT_MM, high]))
    }
  })
  return { near, far, lids }
}

const touches = (a: PlateRect, b: PlateRect) =>
  a.x < b.x + b.w + 1 &&
  b.x < a.x + a.w + 1 &&
  a.y < b.y + b.h + 1 &&
  b.y < a.y + a.h + 1

const _m = new THREE.Matrix4()

/** Boxes in one draw. */
function Boxes({
  boxes,
  color,
  meshRef,
}: {
  boxes: readonly Box3M[]
  color: string
  meshRef?: React.RefObject<THREE.InstancedMesh | null>
}) {
  const own = useRef<THREE.InstancedMesh>(null)
  const ref = meshRef ?? own
  const invalidate = useThree((s) => s.invalidate)
  useLayoutEffect(() => {
    const im = ref.current
    if (!im) return
    boxes.forEach((b, i) => {
      _m.makeScale(...b.size)
      _m.setPosition(...b.center)
      im.setMatrixAt(i, _m)
    })
    im.instanceMatrix.needsUpdate = true
    im.computeBoundingSphere()
    invalidate()
  }, [boxes, ref, invalidate])
  return (
    <instancedMesh
      key={boxes.length}
      ref={ref}
      args={[undefined, undefined, boxes.length]}
      raycast={() => null}
      castShadow
      receiveShadow
    >
      <boxGeometry args={[1, 1, 1]} />
      <meshStandardMaterial color={color} roughness={0.7} />
    </instancedMesh>
  )
}

/** The wiring ducts on a cabinet's plate, their lids on or off. */
export function CabinetDucts({
  frame,
  ducts,
  lids,
}: {
  frame: PlateFrameM
  ducts: readonly CabinetDuct[]
  lids: boolean
}) {
  const boxes = useMemo(() => ductBoxes(frame, ducts), [frame, ducts])
  const near = useRef<THREE.InstancedMesh>(null)
  const far = useRef<THREE.InstancedMesh>(null)
  const invalidate = useThree((s) => s.invalidate)
  const eye = useMemo(() => new THREE.Vector3(), [])
  useFrame(({ camera, size }) => {
    const [n, f] = [near.current, far.current]
    if (!n || !f) return
    n.updateWorldMatrix(true, false)
    const d = Math.max(
      0.1,
      eye
        .set(frame.left - frame.width / 2, frame.top / 2, frame.front)
        .applyMatrix4(n.matrixWorld)
        .distanceTo(camera.position)
    )
    const tan =
      camera instanceof THREE.PerspectiveCamera
        ? Math.tan((camera.fov * Math.PI) / 360) / camera.zoom
        : 1
    const px = ((SLOT_PITCH_MM / 1000) * size.height) / (2 * tan * d)
    const close = px > SLOT_PX * (n.visible ? 0.9 : 1)
    if (n.visible === close && f.visible !== close) return
    n.visible = close
    f.visible = !close
    invalidate()
  })
  useEffect(() => invalidate(), [lids, invalidate])
  if (!ducts.length) return null
  return (
    <group>
      <Boxes boxes={boxes.near} color={DUCT_COLOR} meshRef={near} />
      <Boxes boxes={boxes.far} color={DUCT_COLOR} meshRef={far} />
      {lids && boxes.lids.length > 0 && (
        <Boxes boxes={boxes.lids} color={LID_COLOR} />
      )}
    </group>
  )
}

const RUBBER = "#1d1e21"
const DARK = "#08090a"
/** How thick the rubber edge is (m). */
const EDGE_M = 0.004

/** The cable holes: an opening through the steel with a rubber edge, seen
 * from both sides. */
export function CabinetHoles({
  holes,
  box,
}: {
  holes: readonly HolePlace[]
  box: CabinetBoxM
}) {
  return (
    <>
      {holes.map((h) => (
        <Hole key={h.id} hole={h} box={box} />
      ))}
    </>
  )
}

function Hole({ hole, box }: { hole: HolePlace; box: CabinetBoxM }) {
  const matrix = useMemo(() => {
    const { at, out, u } = holeFrameM(hole, box)
    const z = new THREE.Vector3(...out)
    const x = new THREE.Vector3(...u)
    const y = new THREE.Vector3().crossVectors(z, x)
    return new THREE.Matrix4()
      .makeBasis(x, y, z)
      .setPosition(
        new THREE.Vector3(...at).addScaledVector(z, -CABINET_WALL_M / 2)
      )
  }, [hole, box])
  const w = hole.width_mm / 1000
  const h = (hole.height_mm ?? hole.width_mm) / 1000
  const deep = CABINET_WALL_M + 0.001
  const rubber = <meshStandardMaterial color={RUBBER} roughness={0.9} />
  const dark = <meshBasicMaterial color={DARK} />
  return (
    <group matrix={matrix} matrixAutoUpdate={false}>
      {hole.shape === "round" ? (
        <>
          <mesh rotation={[Math.PI / 2, 0, 0]} raycast={() => null}>
            <cylinderGeometry args={[w / 2, w / 2, deep, 32]} />
            {dark}
          </mesh>
          <mesh raycast={() => null}>
            <torusGeometry args={[w / 2, EDGE_M / 1.3, 8, 40]} />
            {rubber}
          </mesh>
        </>
      ) : (
        <>
          <mesh raycast={() => null}>
            <boxGeometry args={[w, h, deep]} />
            {dark}
          </mesh>
          {[-1, 1].map((s) => (
            <mesh
              key={`h${s}`}
              position={[0, (s * h) / 2, 0]}
              raycast={() => null}
            >
              <boxGeometry args={[w + EDGE_M, EDGE_M, deep + 0.003]} />
              {rubber}
            </mesh>
          ))}
          {[-1, 1].map((s) => (
            <mesh
              key={`w${s}`}
              position={[(s * w) / 2, 0, 0]}
              raycast={() => null}
            >
              <boxGeometry args={[EDGE_M, h - EDGE_M, deep + 0.003]} />
              {rubber}
            </mesh>
          ))}
        </>
      )}
    </group>
  )
}
