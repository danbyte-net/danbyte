import { useEffect, useMemo } from "react"
import { Line } from "@react-three/drei"
import * as THREE from "three"

import type { FloorPlanCablePath } from "@/lib/api"
import type { ExplodeStore } from "@/components/floorplan/level-explode"
import { useTheme } from "@/components/theme-provider"
import { mutesBasemap } from "@/components/floorplan/background-look"

import type { Pt, RaisedRegion } from "../floorplan/raised-floor-shape"
import { slabOutline } from "./building-math"
import type { LevelPlacement } from "./building-math"
import { useCablePaths } from "./cable-trace-3d"
import { ExplodedGroup, ExplodeStretch } from "./level-explode-3d"
import { isMounted } from "../floorplan/mounting"
import { slabOpenings } from "./floor-tiles"
import { Blueprint, liftedOutlines } from "./room"
import { roomLook } from "./room-look"
import { useScene } from "./use-scene"
import { WallMesh } from "./wall-mesh"
import {
  cabinetBoxM,
  cellM,
  cellToWorld,
  floorDeviceBoxM,
  mm,
  rackFootprintM,
  tileWorldPose,
} from "./world"
import type { ScenePayload, SceneTile } from "./world"

/**
 * The other levels of an aligned floor plan around the active one: each
 * placed at its elevation and align offset (building-math.placeLevels).
 * A level below draws simplified - slab, walls and its racks, cabinets and
 * devices as plain boxes - and an upper one in "All" as a ghost: outlines
 * only, contents hidden. Each level loads its own scene, lazily and cached
 * (the same query its own 3D view uses). A click on an object of another
 * level makes that level the active one (`onGo`) and flies to the object.
 * Its floor and walls never do (`onEmpty`), and a ghost takes no pointer at
 * all: what stands behind it gets the click. With
 * `ghostWalls` (cables shown) a level below draws its walls see-through,
 * so the runs climbing its shafts read. `levels` sit at explode 0; each
 * level's group rides the eased `explode` (level-explode-3d.tsx).
 */
export function BuildingLevels({
  levels,
  explode = null,
  onGo,
  onEmpty,
  ghostWalls = false,
  muted = true,
}: {
  levels: LevelPlacement[]
  explode?: ExplodeStore | null
  onGo: (floorId: string, tileId: string) => void
  /** The floor or a wall of another level clicked: a click on nothing. */
  onEmpty: () => void
  ghostWalls?: boolean
  /** Display > Muted background, as the active level draws it (a
   * satellite map is never muted). */
  muted?: boolean
}) {
  return (
    <>
      {levels.map((lv) =>
        lv.look === "solid" || lv.look === "ghost" ? (
          <ExplodedGroup
            key={lv.floor.id}
            explode={explode}
            step={lv.step}
            position={[lv.x, lv.y, lv.z]}
            rotY={lv.rotY}
          >
            <OtherLevel
              placement={lv}
              onGo={onGo}
              onEmpty={onEmpty}
              ghostWalls={ghostWalls}
              muted={muted}
            />
          </ExplodedGroup>
        ) : null
      )}
    </>
  )
}

function OtherLevel({
  placement,
  onGo,
  onEmpty,
  ghostWalls,
  muted,
}: {
  placement: LevelPlacement
  onGo: (floorId: string, tileId: string) => void
  onEmpty: () => void
  ghostWalls: boolean
  muted: boolean
}) {
  const scene = useScene(placement.floor.id)
  if (!scene.data) return null
  return placement.look === "ghost" ? (
    <GhostLevel scene={scene.data} />
  ) : (
    <SimpleLevel
      scene={scene.data}
      ghostWalls={ghostWalls}
      muted={muted}
      onObject={(tileId) => onGo(placement.floor.id, tileId)}
      onEmpty={onEmpty}
    />
  )
}

/** Out of the pointer's way: clicks, and the camera's own rays. */
const NO_RAYCAST = () => null

const NONE: readonly RaisedRegion<unknown>[] = []

/** A level's slab: its outline (exterior walls, else the grid box) as a
 * slab under its floor. */
export function Slab({
  scene,
  opacity = 1,
  sink = false,
  lifted = NONE,
  onClick,
}: {
  scene: ScenePayload
  opacity?: number
  /** See-through raised floors: the slab is open under them. */
  lifted?: readonly RaisedRegion<unknown>[]
  /** Just under the floor: the active level's room draws its own. */
  sink?: boolean
  /** Left out, the slab takes no pointer. */
  onClick?: () => void
}) {
  const look = roomLook(useTheme().theme === "dark")
  const { plan } = scene
  const thick = mm(plan.slab_mm ?? 300)
  const geom = useMemo(() => {
    const c = cellM(plan)
    const pts = slabOutline(scene.walls, plan)
    const shape = new THREE.Shape(
      pts.map(([x, y]) => new THREE.Vector2(x * c, y * c))
    )
    const open = slabOpenings(liftedOutlines(plan, lifted))
    const path = (ring: readonly Pt[]) =>
      ring.map(([x, y]) => new THREE.Vector2(x, y))
    shape.holes = open.holes.map((h) => new THREE.Path(path(h)))
    const shapes = [shape, ...open.islands.map((i) => new THREE.Shape(path(i)))]
    const g = new THREE.ExtrudeGeometry(shapes, {
      depth: thick,
      bevelEnabled: false,
    })
    // Shape (x, y) to the floor (x, z); the extrusion runs down from y = 0.
    g.rotateX(Math.PI / 2)
    if (sink) g.translate(0, -0.005, 0)
    return g
  }, [plan, scene.walls, thick, sink, lifted])
  useEffect(() => () => geom.dispose(), [geom])
  return (
    <mesh
      geometry={geom}
      receiveShadow
      raycast={onClick ? undefined : NO_RAYCAST}
      onClick={
        onClick
          ? (e) => {
              e.stopPropagation()
              onClick()
            }
          : undefined
      }
    >
      <meshStandardMaterial
        color={look.slab}
        roughness={0.95}
        transparent={opacity < 1}
        opacity={opacity}
        depthWrite={opacity >= 1}
      />
    </mesh>
  )
}

/** A box for a tile of another level: a rack, a cabinet or a placed
 * device at its height; nothing for other tiles. */
function tileBox(
  plan: ScenePayload["plan"],
  t: SceneTile
): {
  at: [number, number, number]
  size: [number, number, number]
  rotY: number
} | null {
  const h = t.rack
    ? rackFootprintM(t.rack).height
    : t.cabinet
      ? cabinetBoxM(t.cabinet).height
      : t.device
        ? (floorDeviceBoxM(t.device)?.h ?? 0.5)
        : null
  if (h == null || t.is_zone) return null
  // Its footprint turned by its residual, as the 2D canvas draws it.
  const pose = tileWorldPose(plan, t)
  const [x, z] = pose.centre
  // A hanging device: a small body at its height.
  if (isMounted(t))
    return {
      at: [x, (t.height_above_floor_mm ?? 0) / 1000, z],
      size: [0.2, 0.05, 0.2],
      rotY: pose.residualRotY,
    }
  return {
    at: [x, h / 2, z],
    size: [pose.footprint.w * 0.92, h, pose.footprint.d * 0.92],
    rotY: pose.residualRotY,
  }
}

/** A level below the active one: slab, walls, and boxes for what stands
 * on it - no ports, faceplates or doors. */
function SimpleLevel({
  scene,
  ghostWalls,
  muted,
  onObject,
  onEmpty,
}: {
  scene: ScenePayload
  ghostWalls: boolean
  muted: boolean
  onObject: (tileId: string) => void
  onEmpty: () => void
}) {
  const { plan } = scene
  const dark = useTheme().theme === "dark"
  const boxes = useMemo(
    () =>
      scene.tiles
        .map((t) => ({ t, box: tileBox(plan, t) }))
        .filter((b) => b.box && !b.t.hidden),
    [scene.tiles, plan]
  )
  const [mapW, mapD] = cellToWorld(plan, plan.grid_width, plan.grid_height)
  return (
    <group>
      <Slab scene={scene} onClick={onEmpty} />
      {/* The building's base map lies on the ground level's slab (the
          server sends it for that level only). */}
      {plan.base_map && (
        <Blueprint
          url={plan.base_map}
          w={mapW}
          d={mapD}
          opacity={(plan.map_opacity ?? 60) / 100}
          muted={muted && mutesBasemap(plan.basemap)}
          dark={dark}
          under
          onClick={onEmpty}
        />
      )}
      {(scene.walls ?? []).map((w) => (
        <WallMesh
          key={w.id}
          plan={plan}
          wall={w}
          mode={ghostWalls ? "ghost" : "solid"}
          onPick={(frame) => !frame && onEmpty()}
        />
      ))}
      {boxes.map(({ t, box }) => (
        <mesh
          key={t.id}
          position={box!.at}
          rotation={[0, box!.rotY, 0]}
          castShadow
          onClick={(e) => {
            e.stopPropagation()
            onObject(t.id)
          }}
        >
          <boxGeometry args={box!.size} />
          <meshStandardMaterial color={t.color || "#71717a"} roughness={0.8} />
        </mesh>
      ))}
    </group>
  )
}

/** An upper level in "All": its slab and walls as outlines, nothing that
 * stands on it. It lies over the active level, so it takes no pointer. */
function GhostLevel({ scene }: { scene: ScenePayload }) {
  const look = roomLook(useTheme().theme === "dark")
  const { plan } = scene
  const lines = useMemo(() => {
    const c = cellM(plan)
    const top = mm(plan.ceiling_mm)
    const out: [number, number, number][][] = []
    const ring = slabOutline(scene.walls, plan)
    const loop = [...ring, ring[0]]
    out.push(loop.map(([x, y]) => [x * c, 0, y * c]))
    for (const w of scene.walls ?? []) {
      const h = w.height_mm != null ? mm(w.height_mm) : top
      out.push(w.points.map(([x, y]) => [x * c, h, y * c]))
      out.push(w.points.map(([x, y]) => [x * c, 0.01, y * c]))
    }
    return out
  }, [plan, scene.walls])
  return (
    <group>
      <Slab scene={scene} opacity={0.08} />
      {lines.map((pts, i) =>
        pts.length >= 2 ? (
          <Line
            key={i}
            points={pts}
            raycast={NO_RAYCAST}
            color={look.wallEdge}
            lineWidth={1}
            transparent
            opacity={0.55}
          />
        ) : null
      )}
    </group>
  )
}

/** "Up to": a faint roofline over the cut - the top level's outline at
 * its ceiling. */
export function Roofline({
  placement,
  explode = null,
}: {
  placement: LevelPlacement
  explode?: ExplodeStore | null
}) {
  const scene = useScene(placement.floor.id)
  const look = roomLook(useTheme().theme === "dark")
  const pts = useMemo(() => {
    if (!scene.data) return null
    const { plan } = scene.data
    const c = cellM(plan)
    const ring = slabOutline(scene.data.walls, plan)
    const y = mm(plan.ceiling_mm)
    return [...ring, ring[0]].map(
      ([x, z]) => [x * c, y, z * c] as [number, number, number]
    )
  }, [scene.data])
  if (!pts) return null
  return (
    <ExplodedGroup
      explode={explode}
      step={placement.step}
      position={[placement.x, placement.y, placement.z]}
      rotY={placement.rotY}
    >
      <Line
        points={pts}
        raycast={NO_RAYCAST}
        color={look.wallEdge}
        lineWidth={1}
        dashed
        dashSize={0.4}
        gapSize={0.3}
        transparent
        opacity={0.45}
      />
    </ExplodedGroup>
  )
}

type V3 = [number, number, number]

/** A point of a level (its cells, at height `h` m) in the active world. */
function toWorld(
  lv: LevelPlacement,
  plan: ScenePayload["plan"],
  p: [number, number],
  h: number
): V3 {
  const [x, z] = cellToWorld(plan, p[0], p[1])
  const c = Math.cos(lv.rotY)
  const s = Math.sin(lv.rotY)
  // three.js rotation.y: x' = x cos + z sin, z' = -x sin + z cos.
  return [lv.x + x * c + z * s, lv.y + h, lv.z - x * s + z * c]
}

/** The height (m) a stored leg runs at: its first tray's, its own, else
 * under the ceiling. */
function legHeight(
  plan: ScenePayload["plan"],
  leg: { trays: { elevation_mm: number }[]; elevation_mm?: number }
): number {
  if (leg.trays.length) return mm(leg.trays[0].elevation_mm)
  if (leg.elevation_mm != null) return mm(leg.elevation_mm)
  return mm(plan.ceiling_mm - 300)
}

/** One level's part of a cable between floors, from its end to the riser:
 * world points, the riser end last. */
function partToRiser(
  lv: LevelPlacement,
  scene: ScenePayload,
  cp: FloorPlanCablePath
): V3[] | null {
  const path = cp.path
  const riser = path?.riser
  if (!path || !riser) return null
  const t = scene.tiles.find((x) => x.id === riser.tile)
  if (!t) return null
  const rc: [number, number] = [t.x + t.w / 2, t.y + t.h / 2]
  const pts: V3[] = []
  for (const leg of path.legs) {
    const h = legHeight(scene.plan, leg)
    let line = leg.points
    if (!line.length) continue
    const d0 = Math.hypot(line[0][0] - rc[0], line[0][1] - rc[1])
    const d1 = Math.hypot(
      line[line.length - 1][0] - rc[0],
      line[line.length - 1][1] - rc[1]
    )
    if (d0 < d1) line = [...line].reverse()
    pts.push(toWorld(lv, scene.plan, line[0], 0.9))
    for (const p of line) pts.push(toWorld(lv, scene.plan, p, h))
  }
  pts.push(
    toWorld(
      lv,
      scene.plan,
      rc,
      pts.length ? pts[pts.length - 1][1] - lv.y : 0.9
    )
  )
  return pts
}

/** Cables between floors as one run each: this level's part, the climb up
 * or down the riser, and the other level's part - for every pair of shown
 * levels a cable's riser joins. Also the risers' shafts, faint. */
export function RiserRuns({
  levels,
  explode = null,
  selectedId,
  onSelect,
}: {
  levels: LevelPlacement[]
  explode?: ExplodeStore | null
  selectedId?: string | null
  onSelect?: (cableId: string) => void
}) {
  const shown = levels.filter((l) => l.look === "active" || l.look === "solid")
  return (
    <>
      {shown.map((lv) => (
        <LevelRiserRuns
          key={lv.floor.id}
          level={lv}
          levels={shown}
          explode={explode}
          selectedId={selectedId ?? null}
          onSelect={onSelect}
        />
      ))}
    </>
  )
}

function LevelRiserRuns({
  level,
  levels,
  explode,
  selectedId,
  onSelect,
}: {
  level: LevelPlacement
  levels: LevelPlacement[]
  explode: ExplodeStore | null
  selectedId: string | null
  onSelect?: (cableId: string) => void
}) {
  // Each run is drawn once, from the lower of its two levels.
  const scene = useScene(level.floor.id)
  const paths = useCablePaths(level.floor.id)
  const upper = useMemo(() => {
    const ids = new Set<string>()
    for (const t of scene.data?.tiles ?? [])
      for (const r of t.riser_to ?? []) ids.add(r.floor_plan)
    return levels.filter((l) => ids.has(l.floor.id) && l.index > level.index)
  }, [scene.data, levels, level.index])
  return (
    <>
      {upper.map((other) => (
        <PairRuns
          key={other.floor.id}
          a={level}
          b={other}
          aScene={scene.data}
          aPaths={paths.data?.cables}
          explode={explode}
          selectedId={selectedId}
          onSelect={onSelect}
        />
      ))}
    </>
  )
}

/** A climb from `from` to `to`: where it starts, and its run with the
 * rise normalised to 1 (ExplodeStretch scales y to the rise). */
interface Climb {
  from: V3
  dy: number
  pts: V3[]
}

function climb(from: V3, to: V3): Climb {
  return {
    from,
    dy: to[1] - from[1],
    pts: [
      [0, 0, 0],
      [to[0] - from[0], 1, to[2] - from[2]],
    ],
  }
}

/** The runs between two levels. Each level's part rides its own level's
 * explode lift and the climb between them stretches with the gap, so
 * the explode moves them without rebuilding a line. */
function PairRuns({
  a,
  b,
  aScene,
  aPaths,
  explode,
  selectedId,
  onSelect,
}: {
  a: LevelPlacement
  b: LevelPlacement
  aScene: ScenePayload | undefined
  aPaths: FloorPlanCablePath[] | undefined
  explode: ExplodeStore | null
  selectedId: string | null
  onSelect?: (cableId: string) => void
}) {
  const bScene = useScene(b.floor.id)
  const bPaths = useCablePaths(b.floor.id)
  const look = roomLook(useTheme().theme === "dark")
  const { runs, shafts } = useMemo(() => {
    const out: {
      id: string
      color: string
      pa: V3[]
      pb: V3[]
      climb: Climb
    }[] = []
    const lines: Climb[] = []
    if (!aScene || !bScene.data) return { runs: out, shafts: lines }
    const bTiles = new Map(bScene.data.tiles.map((t) => [t.id, t]))
    for (const t of aScene.tiles) {
      for (const r of t.riser_to ?? []) {
        const u = r.floor_plan === b.floor.id ? bTiles.get(r.id) : null
        if (!u) continue
        lines.push(
          climb(
            toWorld(a, aScene.plan, [t.x + t.w / 2, t.y + t.h / 2], 0),
            toWorld(b, bScene.data.plan, [u.x + u.w / 2, u.y + u.h / 2], 0)
          )
        )
      }
    }
    const far = new Map((bPaths.data?.cables ?? []).map((c) => [c.id, c]))
    for (const cp of aPaths ?? []) {
      const pair = cp.path?.riser
      if (!pair) continue
      const other = far.get(cp.id)
      if (!other?.path?.riser) continue
      const pa = partToRiser(a, aScene, cp)
      const pb = partToRiser(b, bScene.data, other)
      if (!pa || !pb) continue
      out.push({
        id: cp.id,
        color: cp.color || "#0ea5e9",
        pa,
        pb,
        climb: climb(pa[pa.length - 1], pb[pb.length - 1]),
      })
    }
    return { runs: out, shafts: lines }
  }, [a, b, aScene, aPaths, bScene.data, bPaths.data])
  const stretch = (c: Climb, node: React.ReactNode, key: string) => (
    <ExplodeStretch
      key={key}
      explode={explode}
      from={c.from}
      dy={c.dy}
      stepA={a.step}
      stepB={b.step}
    >
      {node}
    </ExplodeStretch>
  )
  return (
    <>
      {shafts.map((c, i) =>
        stretch(
          c,
          <Line
            points={c.pts}
            color={look.wallEdge}
            lineWidth={6}
            transparent
            opacity={0.25}
          />,
          `s${i}`
        )
      )}
      {runs.map((r) => {
        const line = (pts: V3[]) => (
          <Line
            points={pts}
            color={r.color}
            lineWidth={r.id === selectedId ? 4 : 2.5}
            onClick={
              onSelect
                ? (e) => {
                    e.stopPropagation()
                    onSelect(r.id)
                  }
                : undefined
            }
          />
        )
        return (
          <group key={r.id}>
            {r.pa.length >= 2 && (
              <ExplodedGroup explode={explode} step={a.step}>
                {line(r.pa)}
              </ExplodedGroup>
            )}
            {r.pb.length >= 2 && (
              <ExplodedGroup explode={explode} step={b.step}>
                {line(r.pb)}
              </ExplodedGroup>
            )}
            {stretch(r.climb, line(r.climb.pts), "climb")}
          </group>
        )
      })}
    </>
  )
}
