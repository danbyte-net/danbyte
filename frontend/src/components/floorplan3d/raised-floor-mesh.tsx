import { useEffect, useLayoutEffect, useMemo, useRef } from "react"
import { useFrame, useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import * as THREE from "three"
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js"

import { useTheme } from "@/components/theme-provider"

import { mixHex } from "../floorplan/shapes"
import { outlineContains } from "../floorplan/raised-floor-shape"
import type { Pt, RaisedRegion } from "../floorplan/raised-floor-shape"
import { isCameraMoving } from "./camera-motion"
import { TILE_THICK_M, tileFilm, tileMaterial } from "./floor-tiles"
import type { TileFrame } from "./floor-tiles"
import { roomLook } from "./room-look"
import { cellToWorld, mm } from "./world"
import type { ScenePayload } from "./world"

// Mostly render-only construction geometry (owner's rule: build in 2D, view
// in 3D) - the one interaction is the VIEW action of lifting a floor: click
// a pad's edge to look under it.

/** Top-slab elevations, just above the room's grid lines (0.002/0.004). */
const TOP_Y = 0.006
const TOP_THICKNESS = 0.012
/** The finished floor's surface - world.ts's RAISED_FLOOR_TOP_M less the
 * tile grid's hair. */
const SURFACE_Y = TOP_Y + TOP_THICKNESS / 2
/** Standard raised-floor tile pitch (m) - the grid every operator addresses. */
const TILE_M = 0.6
/** Finished-floor opacity at rest, and lifted for the plenum peek. */
const OPACITY_SOLID = 1
const OPACITY_PEEK = 0.14
/** The pit's bottom lies this far under the plenum depth: an underfloor
 * tray hangs at that depth by its middle, so its basket reaches lower. */
const PIT_GAP_M = 0.05
/** What stands under a floor: the pedestals and the bars between them. */
const PEDESTAL_R_M = 0.012
const PEDESTAL_FOOT_M = 0.1
const STRINGER_M = 0.025
const STEEL = "#aeb2b8"
/** Pedestals stand in squares of this size (m), drawn within a distance of
 * the camera: further off a post is thinner than a pixel, and a large hall
 * has ten thousand. */
const PEDESTAL_BLOCK_M = 4
const PEDESTAL_FAR_M = 20
const PEDESTAL_FAR_LOW_M = 10

/** A flat surface over the pieces (world x/z), one geometry, facing up. */
function surface(pieces: readonly Pt[][]): THREE.BufferGeometry {
  const pos: number[] = []
  for (const piece of pieces) {
    const contour = piece.map(([x, z]) => new THREE.Vector2(x, z))
    // Seen from above, z runs down: a clockwise piece faces up.
    const up = THREE.ShapeUtils.isClockWise(contour)
    for (const [a, b, c] of THREE.ShapeUtils.triangulateShape(contour, []))
      for (const i of up ? [a, b, c] : [a, c, b])
        pos.push(contour[i].x, 0, contour[i].y)
  }
  const g = new THREE.BufferGeometry()
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3))
  const normals = new Array<number>(pos.length)
  for (let i = 0; i < pos.length; i += 3) {
    normals[i] = 0
    normals[i + 1] = 1
    normals[i + 2] = 0
  }
  g.setAttribute("normal", new THREE.Float32BufferAttribute(normals, 3))
  return g
}

/** Vertical quads along the outer boundary, from `top` down to `bottom`. */
function skirts(
  outline: readonly Pt[][],
  top: number,
  bottom: number
): THREE.BufferGeometry {
  const pos: number[] = []
  for (const line of outline)
    for (let i = 0; i < line.length - 1; i++) {
      const [x0, z0] = line[i]
      const [x1, z1] = line[i + 1]
      pos.push(
        ...[x0, top, z0, x1, top, z1, x1, bottom, z1],
        ...[x0, top, z0, x1, bottom, z1, x0, bottom, z0]
      )
    }
  const g = new THREE.BufferGeometry()
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3))
  g.computeVertexNormals()
  return g
}

/** The tiles' frame: along the pad's longest outer edge, from that edge's
 * start - a turned hall's tiles turn with it. */
export function tileFrame(
  outline: readonly Pt[][],
  pitch = TILE_M
): TileFrame | null {
  let best: [Pt, Pt] | null = null
  let bestLen = 0
  for (const line of outline)
    for (let i = 0; i < line.length - 1; i++) {
      const len = Math.hypot(
        line[i + 1][0] - line[i][0],
        line[i + 1][1] - line[i][1]
      )
      if (len > bestLen) {
        bestLen = len
        best = [line[i], line[i + 1]]
      }
    }
  if (!best) return null
  const [a, b] = best
  return {
    origin: a,
    dir: [(b[0] - a[0]) / bestLen, (b[1] - a[1]) / bestLen],
    pitch: [pitch, pitch],
  }
}

/** The side of `skirts` that faces the floor's inside. */
function inwardSide(
  pieces: readonly Pt[][],
  outline: readonly Pt[][]
): THREE.Side {
  const line = outline.at(0)
  if (!line || line.length < 2) return THREE.DoubleSide
  const [a, b] = line
  const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1
  // A millimetre along the skirt's front normal, from the middle.
  const p: Pt = [
    (a[0] + b[0]) / 2 + ((b[1] - a[1]) / len) * 1e-3,
    (a[1] + b[1]) / 2 - ((b[0] - a[0]) / len) * 1e-3,
  ]
  return pieces.some((q) => outlineContains(q, p, 0))
    ? THREE.FrontSide
    : THREE.BackSide
}

/**
 * The joints of the tiles over the pieces (world x/z): lines along both
 * axes of `tileFrame`, each cut to the pieces.
 */
export function tileGrid(
  pieces: readonly Pt[][],
  outline: readonly Pt[][],
  pitch = TILE_M
): number[] {
  const frame = tileFrame(outline, pitch)
  if (!frame) return []
  const origin = frame.origin
  const [ux, uz] = frame.dir
  // (u, v): along the edge, and across it.
  const toUV = ([x, z]: Pt): Pt => {
    const dx = x - origin[0]
    const dz = z - origin[1]
    return [dx * ux + dz * uz, -dx * uz + dz * ux]
  }
  const toXZ = (u: number, v: number): Pt => [
    origin[0] + u * ux - v * uz,
    origin[1] + u * uz + v * ux,
  ]
  const uvPieces = pieces.map((p) => p.map(toUV))
  const all = uvPieces.flat()
  const out: number[] = []
  // Lines of constant `axis` (0: u, 1: v) at each pitch inside the span.
  for (const axis of [0, 1] as const) {
    const other = axis === 0 ? 1 : 0
    const lo = Math.min(...all.map((p) => p[axis]))
    const hi = Math.max(...all.map((p) => p[axis]))
    for (
      let c = Math.ceil((lo + 1e-6) / pitch) * pitch;
      c < hi - 1e-6;
      c += pitch
    ) {
      for (const poly of uvPieces) {
        const hits: number[] = []
        for (let i = 0; i < poly.length; i++) {
          const a = poly[i]
          const b = poly[(i + 1) % poly.length]
          if (a[axis] > c !== b[axis] > c) {
            const t = (c - a[axis]) / (b[axis] - a[axis])
            hits.push(a[other] + t * (b[other] - a[other]))
          }
        }
        hits.sort((p, q) => p - q)
        for (let i = 0; i + 1 < hits.length; i += 2) {
          const p0 = axis === 0 ? toXZ(c, hits[i]) : toXZ(hits[i], c)
          const p1 = axis === 0 ? toXZ(c, hits[i + 1]) : toXZ(hits[i + 1], c)
          out.push(p0[0], 0, p0[1], p1[0], 0, p1[1])
        }
      }
    }
  }
  return out
}

/**
 * Where the pedestals stand (world x/z): under every crossing of two
 * joints, where a joint meets the floor's edge, and at its corners.
 */
export function pedestalPoints(
  pieces: readonly Pt[][],
  outline: readonly Pt[][],
  pitch = TILE_M
): Pt[] {
  const frame = tileFrame(outline, pitch)
  if (!frame) return []
  const seen = new Set<string>()
  const out: Pt[] = []
  const add = (x: number, z: number) => {
    const key = `${Math.round(x * 100)}:${Math.round(z * 100)}`
    if (seen.has(key)) return
    seen.add(key)
    out.push([x, z])
  }
  for (const line of outline) for (const [x, z] of line) add(x, z)
  const grid = tileGrid(pieces, outline, pitch)
  const [ux, uz] = frame.dir
  for (let i = 0; i < grid.length; i += 6) {
    const [x0, , z0, x1, , z1] = grid.slice(i, i + 6)
    add(x0, z0)
    add(x1, z1)
    // Along the lines of the first axis only: the others cross them.
    const len = Math.hypot(x1 - x0, z1 - z0)
    if (Math.abs((x1 - x0) * ux + (z1 - z0) * uz) < len * 0.5) continue
    const along = (x0 - frame.origin[0]) * ux + (z0 - frame.origin[1]) * uz
    const first = Math.ceil(along / pitch) * pitch - along
    const step = (x1 - x0) * ux + (z1 - z0) * uz > 0 ? 1 : -1
    for (let t = step > 0 ? first : pitch - first; t < len - 1e-6; t += pitch) {
      const x = x0 + ((x1 - x0) / len) * t
      const z = z0 + ((z1 - z0) / len) * t
      if (pieces.some((p) => outlineContains(p, [x, z], 1e-6))) add(x, z)
    }
  }
  return out
}

/** A pedestal `height` tall with its foot at y 0: the post and its plate. */
function pedestalGeometry(height: number): THREE.BufferGeometry {
  const post = new THREE.CylinderGeometry(
    PEDESTAL_R_M,
    PEDESTAL_R_M,
    height,
    6,
    1,
    true
  )
  post.translate(0, height / 2, 0)
  const foot = new THREE.PlaneGeometry(PEDESTAL_FOOT_M, PEDESTAL_FOOT_M)
  foot.rotateX(-Math.PI / 2)
  foot.translate(0, 0.004, 0)
  const g = mergeGeometries([post, foot])
  post.dispose()
  foot.dispose()
  return g
}

/** What the tiles lie on, drawn only while a floor is see-through: the
 * pedestals and the stringers between them. Decoration, not recorded. */
function Understructure({
  pieces,
  outline,
  depth,
  low,
}: {
  pieces: readonly Pt[][]
  outline: readonly Pt[][]
  depth: number
  low: boolean
}) {
  const far = low ? PEDESTAL_FAR_LOW_M : PEDESTAL_FAR_M
  const drawn = useMemo(() => {
    const top = SURFACE_Y - TILE_THICK_M
    const bottom = -depth - PIT_GAP_M
    const steel = new THREE.MeshLambertMaterial({ color: STEEL })
    const at = pedestalPoints(pieces, outline)
    const posts = new THREE.InstancedMesh(
      pedestalGeometry(top - bottom),
      steel,
      Math.max(1, at.length)
    )
    posts.count = 0
    // Which are drawn changes with the camera; their bounds don't.
    const bounds = new THREE.Box3().setFromPoints(
      at.map(([x, z]) => new THREE.Vector3(x, top, z))
    )
    posts.boundingBox = bounds
      .clone()
      .expandByPoint(bounds.min.clone().setY(bottom))
    posts.boundingSphere = posts.boundingBox.getBoundingSphere(
      new THREE.Sphere()
    )
    const blocks = new Map<string, { x: number; z: number; at: Pt[] }>()
    for (const p of at) {
      const [i, k] = p.map((v) => Math.floor(v / PEDESTAL_BLOCK_M))
      const block = blocks.get(`${i}:${k}`) ?? {
        x: (i + 0.5) * PEDESTAL_BLOCK_M,
        z: (k + 0.5) * PEDESTAL_BLOCK_M,
        at: [],
      }
      block.at.push(p)
      blocks.set(`${i}:${k}`, block)
    }
    const m = new THREE.Matrix4()
    const lines: [number, number, number, number][] = []
    const grid = tileGrid(pieces, outline)
    for (let i = 0; i < grid.length; i += 6)
      lines.push([grid[i], grid[i + 2], grid[i + 3], grid[i + 5]])
    for (const line of outline)
      for (let i = 0; i < line.length - 1; i++)
        lines.push([...line[i], ...line[i + 1]])
    const bars = new THREE.InstancedMesh(
      new THREE.BoxGeometry(1, 1, 1),
      steel,
      Math.max(1, lines.length)
    )
    bars.count = lines.length
    const q = new THREE.Quaternion()
    const up = new THREE.Vector3(0, 1, 0)
    lines.forEach(([x0, z0, x1, z1], i) =>
      bars.setMatrixAt(
        i,
        m.compose(
          new THREE.Vector3((x0 + x1) / 2, top - STRINGER_M / 2, (z0 + z1) / 2),
          q.setFromAxisAngle(up, -Math.atan2(z1 - z0, x1 - x0)),
          new THREE.Vector3(
            Math.hypot(x1 - x0, z1 - z0),
            STRINGER_M,
            STRINGER_M
          )
        )
      )
    )
    for (const im of [posts, bars]) im.raycast = () => null
    return { posts, bars, steel, bottom, blocks: [...blocks.values()] }
  }, [pieces, outline, depth])
  const shown = useRef<{ of: unknown; key: string }>({ of: null, key: "" })
  useFrame(({ camera }) => {
    const { posts, blocks, bottom } = drawn
    if (shown.current.of === drawn && isCameraMoving()) return
    const c = camera.position
    const near = blocks.filter(
      (b) => Math.hypot(b.x - c.x, c.y, b.z - c.z) < far
    )
    const key = near.map((b) => `${b.x}:${b.z}`).join()
    if (shown.current.of === drawn && shown.current.key === key) return
    shown.current = { of: drawn, key }
    const m = new THREE.Matrix4()
    let n = 0
    for (const b of near)
      for (const [x, z] of b.at)
        posts.setMatrixAt(n++, m.makeTranslation(x, bottom, z))
    posts.count = n
    posts.instanceMatrix.needsUpdate = true
  })
  useEffect(
    () => () => {
      for (const im of [drawn.posts, drawn.bars]) {
        im.geometry.dispose()
        im.dispose()
      }
      drawn.steel.dispose()
    },
    [drawn]
  )
  return (
    <>
      <primitive object={drawn.posts} />
      <primitive object={drawn.bars} />
    </>
  )
}

/**
 * One raised-floor pad - touching raised floors of one depth and colour
 * (raised-floor-shape.ts's region): the tiled surface (floor-tiles.ts), a
 * solid edge as thick as a tile round its outside, and under it the pit
 * down to the structural slab. `peek` (the global toggle, x-ray, or this
 * pad lifted by clicking its edge) fades the top over ~0.4 s and shows the
 * pedestals, so the underfloor trays and cables read in the void they live
 * in. The fade invalidates only while it is moving.
 */
export function RaisedFloorMesh({
  plan,
  region,
  peek,
  low = false,
  onToggleLift,
}: {
  plan: ScenePayload["plan"]
  region: RaisedRegion<{ id: string }>
  peek: boolean
  /** Low quality: pedestals only close by. */
  low?: boolean
  /** Click on the pad's edge - the per-pad lift. */
  onToggleLift?: (areaIds: string[]) => void
}) {
  const depth = mm(region.plenum_mm)
  const look = roomLook(useTheme().theme === "dark")
  const tint = region.color || look.tile
  const edge = region.color
    ? mixHex(region.color, look.tileEdge, 0.35)
    : look.tileEdge
  const ids = region.rows.map((r) => r.id)

  const geo = useMemo(() => {
    const w = (p: Pt): Pt => cellToWorld(plan, p[0], p[1])
    const pieces = region.pieces.map((p) => p.map(w))
    const outline = region.outline.map((l) => l.map(w))
    const frame = tileFrame(outline) ?? {
      origin: [0, 0],
      dir: [1, 0],
      pitch: [TILE_M, TILE_M],
    }
    return {
      pieces,
      outline,
      top: surface(pieces),
      edge: skirts(outline, SURFACE_Y, SURFACE_Y - TILE_THICK_M),
      inward: inwardSide(pieces, outline),
      side: skirts(outline, SURFACE_Y - TILE_THICK_M, -depth - PIT_GAP_M),
      tiles: tileMaterial(frame, false),
      film: tileFilm(frame, false, OPACITY_PEEK),
    }
  }, [plan, region, depth])
  useEffect(
    () => () => {
      geo.top.dispose()
      geo.edge.dispose()
      geo.side.dispose()
      geo.tiles.dispose()
      geo.film.dispose()
    },
    [geo]
  )

  // The lift animates the top's opacity toward its target; frames are
  // demanded only while the value is still moving. A closed floor is
  // opaque, so it costs no blending and hides what is under it.
  // Once see-through it changes to the film, which takes no light.
  const invalidate = useThree((s) => s.invalidate)
  const top = useRef<THREE.Mesh>(null)
  const peekRef = useRef(peek)
  useLayoutEffect(() => {
    peekRef.current = peek
    geo.tiles.color.set(tint)
    geo.film.color.set(tint)
    invalidate()
  }, [peek, tint, geo, invalidate])
  useLayoutEffect(() => {
    // A rebuilt floor opens as it stands, without a fade.
    setOpacity(geo.tiles, peekRef.current ? OPACITY_PEEK : OPACITY_SOLID)
  }, [geo])
  useFrame((_, dt) => {
    const m = geo.tiles
    const target = peek ? OPACITY_PEEK : OPACITY_SOLID
    const diff = target - m.opacity
    if (top.current)
      top.current.material = peek && diff === 0 ? geo.film : geo.tiles
    if (diff === 0) return
    setOpacity(
      m,
      Math.abs(diff) < 0.01 ? target : m.opacity + diff * Math.min(1, dt * 8)
    )
    invalidate()
  })

  const lift = onToggleLift && {
    onClick: (e: ThreeEvent<MouseEvent>) => {
      e.stopPropagation()
      onToggleLift(ids)
    },
    onPointerOver: (e: ThreeEvent<PointerEvent>) => {
      e.stopPropagation()
      document.body.style.cursor = "pointer"
    },
    onPointerOut: () => {
      document.body.style.cursor = ""
    },
  }

  return (
    <group>
      {/* Finished floor. */}
      <mesh
        ref={top}
        geometry={geo.top}
        material={geo.tiles}
        position={[0, SURFACE_Y, 0]}
        raycast={() => null}
        receiveShadow
      />
      {/* The tiles' edge, along the outside only, and the side of the pit
          below it: the lift's click target - clicking the TOP would steal
          every deselect click on the pad. */}
      <mesh geometry={geo.edge} {...lift}>
        <meshStandardMaterial
          color={edge}
          roughness={0.8}
          side={THREE.DoubleSide}
        />
      </mesh>
      <mesh geometry={geo.side} {...lift}>
        {/* Lifted: the pit's wall, seen from inside only, so that it never
            stands in front of what lies in the pit. Keyed, as the two
            differ in what is compiled in. */}
        {peek ? (
          <meshLambertMaterial key="pit" color={look.pit} side={geo.inward} />
        ) : (
          <meshStandardMaterial
            key="closed"
            color={edge}
            roughness={1}
            transparent
            opacity={0.25}
            depthWrite={false}
            side={THREE.DoubleSide}
          />
        )}
      </mesh>
      {peek && (
        <>
          {/* The structural slab. */}
          <mesh
            geometry={geo.top}
            position={[0, -depth - PIT_GAP_M, 0]}
            raycast={() => null}
          >
            <meshLambertMaterial color={look.pit} />
          </mesh>
          <Understructure
            pieces={geo.pieces}
            outline={geo.outline}
            depth={depth}
            low={low}
          />
        </>
      )}
    </group>
  )
}

function setOpacity(m: THREE.MeshStandardMaterial, opacity: number): void {
  m.opacity = opacity
  const solid = opacity === OPACITY_SOLID
  if (m.transparent === solid) {
    m.transparent = !solid
    // Opaque or blended is compiled into the shader.
    m.needsUpdate = true
  }
  m.depthWrite = solid
}
