import { useEffect, useMemo, useRef, useState } from "react"
import { useFrame, useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import * as THREE from "three"

import { isCameraMoving } from "./camera-motion"
import { pickCord } from "./cord-pick"
import { buildLoopMesh, loopLevel } from "./loop-mesh"
import type { LoopLevel, LoopTube } from "./loop-mesh"
import type { RoomLay } from "./tray-lay"

/**
 * The room's cables as a few meshes instead of one each: every cable a
 * round tube close by, thinner stuff further off, and a line from across
 * the hall, where a tray's cables look like one band. The pointer is tested
 * against the cables' own lines, so it hits the one that is drawn.
 */

type V3 = [number, number, number]

/** A cable to draw: a cord's tube (loop-mesh), its bends in its points. */
export type CableTube = Omit<LoopTube, "cord" | "bend">

/** Leave out the points a straight or nearly straight stretch does not
 * need: a new one after every 4 degrees of turn. */
export function thinPoints(points: readonly V3[]): V3[] {
  if (points.length < 3) return [...points]
  const out = [points[0]]
  let from: V3 | null = null
  for (let i = 1; i < points.length; i++) {
    const [a, b] = [points[i - 1], points[i]]
    const d: V3 = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
    const l = Math.hypot(...d)
    if (l < 1e-6) continue
    const u: V3 = [d[0] / l, d[1] / l, d[2] / l]
    if (from && from[0] * u[0] + from[1] * u[1] + from[2] * u[2] < 0.9976) {
      out.push(a)
      from = u
    }
    from ??= u
  }
  out.push(points[points.length - 1])
  return out
}

/** The room is cut into cells this wide (m), each one mesh, so that only
 * what is near is drawn in detail. */
const CELL_M = 2.5
/** A cable is cut about this often (m), on a straight, never in a bend. */
const PIECE_M = 1.5
/** The most triangles drawn as fine and as any tubes, the nearest cells
 * first: a hall's thousand cables must not cost more than its racks. */
const FINE_TRIS = 100_000
const TUBE_TRIS = 450_000

/** Below this many pixels a cable is a line. */
const LINE_PX = 0.9
const CORD_M = 0.006

type Level = LoopLevel | "line"

/** What a chunk is drawn as at this many pixels per metre. */
export function cableLevel(pxPerM: number, now: Level): Level {
  if (CORD_M * pxPerM < LINE_PX * (now === "line" ? 1.2 : 1)) return "line"
  return loopLevel(pxPerM, now === "line" ? "coarse" : now)
}

interface Chunk {
  tubes: CableTube[]
  /** Its stretches between two points: what its triangles count by. */
  spans: number
  /** Points on its cables no more than a metre apart, one per metre cell. */
  near: V3[]
  boxes: THREE.Box3[]
}

/** The height of a cable's longest straight: where it lies in its tray. */
function lieY(t: CableTube): number {
  let long = 0
  let y = 0
  for (let i = 1; i < t.points.length; i++) {
    const [a, b] = [t.points[i - 1], t.points[i]]
    const l = Math.hypot(b[0] - a[0], b[2] - a[2])
    if (l > long) [long, y] = [l, (a[1] + b[1]) / 2]
  }
  return y
}

/** A cable as pieces to put in cells. A cord of several jackets stays
 * whole: its jackets must not turn from piece to piece. */
export function cablePieces(t: CableTube): CableTube[] {
  if (t.jacket.count > 1) return [t]
  const out: CableTube[] = []
  let now: V3[] = [t.points[0]]
  let run = 0
  const cut = (p: V3) => {
    now.push(p)
    out.push({ ...t, points: now })
    now = [p]
    run = 0
  }
  for (let i = 1; i < t.points.length; i++) {
    const [a, b] = [t.points[i - 1], t.points[i]]
    const l = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2])
    // Only where there is straight on both sides of the cut.
    if (l > 0.2 && run + l > PIECE_M) {
      const n = Math.max(2, Math.ceil(l / PIECE_M))
      for (let k = 1; k < n; k++)
        cut([
          a[0] + ((b[0] - a[0]) * k) / n,
          a[1] + ((b[1] - a[1]) * k) / n,
          a[2] + ((b[2] - a[2]) * k) / n,
        ])
      run = l / n
    } else run += l
    now.push(b)
  }
  out.push({ ...t, points: now })
  return out
}

function chunksOf(tubes: readonly CableTube[]): Chunk[] {
  const rooms = new Map<string, CableTube[]>()
  for (const t of tubes)
    for (const piece of cablePieces(t)) {
      const mid = piece.points[Math.floor(piece.points.length / 2)]
      const at = piece.points[0]
      const key = [0, 2]
        .map((x) => Math.floor((mid[x] + at[x]) / 2 / CELL_M))
        .join(":")
      const list = rooms.get(key)
      if (list) list.push(piece)
      else rooms.set(key, [piece])
    }
  const out: Chunk[] = []
  for (const list of rooms.values()) {
    // The upper layers first: they hide the ones below, which then cost
    // next to nothing.
    const part = list
      .map((t) => ({ t, y: lieY(t) }))
      .sort((a, b) => b.y - a.y)
      .map((x) => x.t)
    const cells = new Map<string, THREE.Box3>()
    const p = new THREE.Vector3()
    for (const t of part)
      for (let k = 1; k < t.points.length; k++) {
        const [a, b] = [t.points[k - 1], t.points[k]]
        const n = Math.max(
          1,
          Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]))
        )
        for (let j = k === 1 ? 0 : 1; j <= n; j++) {
          const f = j / n
          p.set(
            a[0] + (b[0] - a[0]) * f,
            a[1] + (b[1] - a[1]) * f,
            a[2] + (b[2] - a[2]) * f
          )
          const key = `${Math.floor(p.x)}:${Math.floor(p.y)}:${Math.floor(p.z)}`
          const box = cells.get(key)
          if (box) box.expandByPoint(p)
          else cells.set(key, new THREE.Box3(p.clone(), p.clone()))
        }
      }
    const boxes = [...cells.values()]
    out.push({
      tubes: part,
      spans: part.reduce(
        (n, t) => n + (t.points.length - 1) * t.jacket.count,
        0
      ),
      boxes,
      near: boxes.map((b) => b.getCenter(p).toArray()),
    })
  }
  return out
}

function lineGeometry(tubes: readonly CableTube[]): THREE.BufferGeometry {
  const n = tubes.reduce((s, t) => s + 2 * (t.points.length - 1), 0)
  const pos = new Float32Array(n * 3)
  const col = new Float32Array(n * 3)
  const color = new THREE.Color()
  let v = 0
  for (const t of tubes) {
    color.set(t.color)
    for (let i = 1; i < t.points.length; i++)
      for (const p of [t.points[i - 1], t.points[i]]) {
        pos.set(p, v)
        col.set([color.r, color.g, color.b], v)
        v += 3
      }
  }
  const g = new THREE.BufferGeometry()
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3))
  g.setAttribute("color", new THREE.BufferAttribute(col, 3))
  return g
}

const asLoops = (tubes: readonly CableTube[]) =>
  tubes as unknown as readonly LoopTube[]

/** The cable under the pointer (cord-pick). `pixel`: a pixel's size at one
 * metre from the eye (m). */
export function pickCable(
  tubes: readonly CableTube[],
  boxes: readonly THREE.Box3[],
  ray: THREE.Ray,
  pixel: number,
  held: number | null = null
): { index: number; point: THREE.Vector3; distance: number } | null {
  const hit = pickCord(tubes, boxes, ray, pixel, held)
  return (
    hit && {
      index: hit.index,
      distance: hit.distance,
      point: ray.at(hit.distance, new THREE.Vector3()),
    }
  )
}

/** Each cable's box. */
export function pickBoxes(tubes: readonly CableTube[]): THREE.Box3[] {
  const p = new THREE.Vector3()
  return tubes.map((t) => {
    const b = new THREE.Box3()
    for (const q of t.points) b.expandByPoint(p.fromArray(q))
    return b.expandByScalar(t.radius)
  })
}

/** A guessed route steps back, as on the plan in 2D (cable-draw
 * `CABLE_LINE.inferred`): thinner and lighter. */
export const GUESS_WIDTH = 0.6
export const GUESS_OPACITY = 0.45

/** The cables as they are drawn at rest. */
export function atRest(
  tubes: readonly CableTube[],
  guess: boolean
): readonly CableTube[] {
  if (!guess) return tubes
  return tubes.map((t) => ({
    ...t,
    radius: t.radius * GUESS_WIDTH,
    jacket: {
      ...t.jacket,
      radius: t.jacket.radius * GUESS_WIDTH,
      pitch: t.jacket.pitch * GUESS_WIDTH,
    },
  }))
}

const BUNDLE_COLOR = "#52525b"

const NO_BUNDLES: RoomLay["bundles"] = []

export function MergedCables({
  tubes,
  bundles = NO_BUNDLES,
  guess = false,
  hidden,
  xray,
  dim,
  order,
  onSelect,
}: {
  tubes: readonly CableTube[]
  bundles?: RoomLay["bundles"]
  /** Guessed routes: thinner and lighter until pointed at. */
  guess?: boolean
  /** Drawn by someone else: the selected and the traced. */
  hidden: ReadonlySet<string>
  xray: boolean
  /** How far they step back, or null. */
  dim: number | null
  order: number
  /** With where it was pressed (m). */
  onSelect: (cableId: string, at?: [number, number, number]) => void
}) {
  const invalidate = useThree((s) => s.invalidate)
  const [hovered, setHovered] = useState<string | null>(null)
  const shown = useMemo(
    () => (hidden.size ? tubes.filter((t) => !hidden.has(t.cableId)) : tubes),
    [tubes, hidden]
  )
  const chunks = useMemo(() => chunksOf(atRest(shown, guess)), [shown, guess])
  const drawn = useMemo(() => {
    const solid = new THREE.MeshStandardMaterial({
      vertexColors: true,
      roughness: 0.45,
      metalness: 0,
    })
    const plain = new THREE.MeshLambertMaterial({ vertexColors: true })
    const line = new THREE.LineBasicMaterial({ vertexColors: true })
    const group = new THREE.Group()
    const parts = chunks.map((c) => {
      const mesh = new THREE.Mesh<THREE.BufferGeometry, THREE.Material>(
        new THREE.BufferGeometry(),
        solid
      )
      const lines = new THREE.LineSegments(new THREE.BufferGeometry(), line)
      mesh.visible = lines.visible = false
      mesh.userData.boxes = c.boxes
      mesh.raycast = lines.raycast = () => {}
      group.add(mesh, lines)
      return { mesh, lines, level: null as Level | null, hasLines: false }
    })
    return { group, parts, solid, plain, line }
  }, [chunks])
  useEffect(
    () => () => {
      for (const p of drawn.parts) {
        p.mesh.geometry.dispose()
        p.lines.geometry.dispose()
      }
      drawn.solid.dispose()
      drawn.plain.dispose()
      drawn.line.dispose()
    },
    [drawn]
  )
  useEffect(() => {
    for (const m of [drawn.solid, drawn.plain, drawn.line]) {
      m.depthTest = !xray
      m.transparent = xray || guess || dim !== null
      m.opacity = dim ?? (guess ? GUESS_OPACITY : xray ? 0.75 : 1)
      m.depthWrite = dim === null
      m.needsUpdate = true
    }
    for (const o of drawn.group.children) o.renderOrder = order
    invalidate()
  }, [drawn, xray, guess, dim, order, invalidate])

  useFrame(({ camera, size }) => {
    if (drawn.parts.length && drawn.parts[0].level && isCameraMoving()) return
    const tan =
      camera instanceof THREE.PerspectiveCamera
        ? Math.tan((camera.fov * Math.PI) / 360) / camera.zoom
        : 0
    const pxPerM = (d: number) =>
      tan
        ? size.height / (2 * tan * Math.max(0.1, d))
        : (camera as THREE.OrthographicCamera).zoom
    const { x, y, z } = camera.position
    const dist = chunks.map((c) =>
      c.near.reduce(
        (m, p) => Math.min(m, Math.hypot(p[0] - x, p[1] - y, p[2] - z)),
        Infinity
      )
    )
    // Guesses get along with a quarter of the triangles.
    const [most, mostFine] = guess ? [TUBE_TRIS / 4, 0] : [TUBE_TRIS, FINE_TRIS]
    let tris = 0
    for (const i of dist.map((_, k) => k).sort((a, b) => dist[a] - dist[b])) {
      const part = drawn.parts[i]
      const { tubes: own, spans } = chunks[i]
      let level = cableLevel(pxPerM(dist[i]), part.level ?? "coarse")
      if (level === "near" && tris + spans * 28 > mostFine) level = "fine"
      if (level === "fine" && tris + spans * 16 > mostFine) level = "coarse"
      // Coarse takes every second point, five sides round.
      const cost = spans * { near: 28, fine: 16, coarse: 5, line: 0 }[level]
      if (level !== "line" && tris + cost > most) level = "line"
      if (level !== "line") tris += cost
      if (level === part.level) continue
      part.level = level
      part.mesh.visible = level !== "line"
      part.lines.visible = level === "line"
      if (level === "line") {
        if (!part.hasLines) part.lines.geometry = lineGeometry(own)
        part.hasLines = true
      } else {
        part.mesh.material = level === "coarse" ? drawn.plain : drawn.solid
        part.mesh.geometry.dispose()
        part.mesh.geometry =
          buildLoopMesh(asLoops(own), level)?.geometry ??
          new THREE.BufferGeometry()
      }
      invalidate()
    }
  }, -1)

  const over = useRef<string | null>(null)
  // The pointer's object: nothing to see, and hit where a cable is.
  const pick = useMemo(() => {
    const boxes = pickBoxes(shown)
    const o = new THREE.Mesh()
    o.visible = false
    const ends = bundles.map((b) => ({
      a: new THREE.Vector3(...b.points[0]),
      b: new THREE.Vector3(...b.points[1]),
      r: b.radius,
    }))
    const on = new THREE.Vector3()
    o.raycast = (rc, hits) => {
      const cam = rc.camera
      const pixel =
        cam instanceof THREE.PerspectiveCamera
          ? (2 * Math.tan((cam.fov * Math.PI) / 360)) / 1000
          : 0
      const held = shown.findIndex((t) => t.cableId === over.current)
      const hit = pickCable(shown, boxes, rc.ray, pixel, held < 0 ? null : held)
      if (!hit || hit.distance < rc.near || hit.distance > rc.far) return
      // Inside the round bundle there is no single cable to point at.
      for (const e of ends)
        if (
          rc.ray.distanceSqToSegment(e.a, e.b, on) < e.r ** 2 &&
          on.distanceTo(rc.ray.origin) - e.r < hit.distance
        )
          return
      hits.push({
        distance: hit.distance,
        point: hit.point,
        object: o,
        instanceId: hit.index,
      })
    }
    return o
  }, [shown, bundles])
  const at = (e: ThreeEvent<PointerEvent | MouseEvent>) =>
    e.instanceId === undefined ? null : (shown[e.instanceId]?.cableId ?? null)
  const hover = (id: string | null) => {
    if (over.current === id) return
    over.current = id
    setHovered(id)
    document.body.style.cursor = id ? "pointer" : ""
  }
  useEffect(
    () => () => {
      if (over.current) document.body.style.cursor = ""
    },
    []
  )

  const lit = useMemo(() => {
    const t = hovered ? shown.find((x) => x.cableId === hovered) : undefined
    if (!t) return null
    // A touch thicker, to lie over the one in the mesh.
    const thick = {
      ...t,
      jacket: { ...t.jacket, radius: t.jacket.radius * 1.06 },
    }
    return { mesh: buildLoopMesh(asLoops([thick]), "fine"), color: t.color }
  }, [shown, hovered])
  useEffect(() => () => lit?.mesh?.geometry.dispose(), [lit])

  const tied = useMemo(
    () =>
      bundles.length
        ? buildLoopMesh(
            asLoops(
              bundles.map((b, i) => ({
                cableId: String(i),
                points: b.points,
                color: BUNDLE_COLOR,
                radius: b.radius,
                jacket: { radius: b.radius, pitch: 0, count: 1 },
                startUp: null,
                endUp: null,
                apart: [0, 0],
              }))
            ),
            "fine"
          )
        : null,
    [bundles]
  )
  useEffect(() => () => tied?.geometry.dispose(), [tied])

  return (
    <>
      <primitive object={drawn.group} />
      {tied && (
        <mesh
          geometry={tied.geometry}
          material={drawn.solid}
          renderOrder={order}
          raycast={() => null}
        />
      )}
      {lit?.mesh && (
        <mesh
          geometry={lit.mesh.geometry}
          raycast={() => null}
          renderOrder={order + 1}
        >
          <meshStandardMaterial
            color={lit.color}
            emissive={lit.color}
            emissiveIntensity={0.5}
            roughness={0.45}
            depthTest={!xray}
          />
        </mesh>
      )}
      <primitive
        object={pick}
        onClick={(e: ThreeEvent<MouseEvent>) => {
          const id = at(e)
          if (!id) return
          e.stopPropagation()
          onSelect(id, e.point.toArray())
        }}
        onPointerOver={(e: ThreeEvent<PointerEvent>) => {
          e.stopPropagation()
          hover(at(e))
        }}
        onPointerMove={(e: ThreeEvent<PointerEvent>) => {
          e.stopPropagation()
          hover(at(e))
        }}
        onPointerOut={() => hover(null)}
      />
    </>
  )
}
