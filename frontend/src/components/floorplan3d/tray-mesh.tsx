import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { useFrame } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import * as THREE from "three"
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js"

import { useTheme } from "@/components/theme-provider"
import type { RenderQuality } from "@/lib/render-quality"

import { isCameraMoving } from "./camera-motion"
import { roomLook } from "./room-look"
import { Matrices, WIRE_R_M, trayPieces } from "./tray-basket"
import type { TrayPiece, TrayRoom, TrayRun } from "./tray-basket"
import { TRAY_H_M, TRAY_W_M } from "./world"

/** Galvanised wire, and the steel that holds it up. */
const TRAY_STEEL = "#d3d6da"
const SUPPORT_STEEL = "#c3c7cc"
const TRAY_SELECTED = "#0ea5e9"
const TRAY_HOVER = "#7dd3fc"

/** Wires within the first distance (m), rails within the second, a flat
 * band beyond. A piece goes back only `LEAVE` times as far out, so an orbit
 * on the border doesn't switch back and forth. */
const TIERS_M: Record<RenderQuality, [number, number]> = {
  high: [12, 34],
  medium: [8, 24],
  low: [5, 16],
  flat: [5, 16],
}
const LEAVE = 1.2
type Tier = 0 | 1 | 2

export function trayTier(
  distance: number,
  now: Tier,
  quality: RenderQuality
): Tier {
  const tiers = TIERS_M[quality]
  const within = (i: 0 | 1) => distance < tiers[i] * (now <= i ? LEAVE : 1)
  return within(0) ? 0 : within(1) ? 1 : 2
}

/** One cross wire: across the floor and up both sides. */
function hoopGeometry(): THREE.BufferGeometry {
  const x = TRAY_W_M / 2 + 2 * WIRE_R_M
  const low = -TRAY_H_M / 2 + WIRE_R_M
  const high = TRAY_H_M / 2 - WIRE_R_M
  const m = new Matrices()
  m.rod([0, low, -x], [0, low, x], WIRE_R_M)
  m.rod([0, low, -x], [0, high, -x], WIRE_R_M)
  m.rod([0, low, x], [0, high, x], WIRE_R_M)
  const parts = [0, 1, 2].map((i) =>
    rodGeometry().applyMatrix4(new THREE.Matrix4().fromArray(m.data, i * 16))
  )
  const g = mergeGeometries(parts)
  parts.forEach((p) => p.dispose())
  return g
}

/** Four sides, lit as round: a wire is a few pixels wide at most. */
const rodGeometry = () => new THREE.CylinderGeometry(1, 1, 1, 4, 1, true)

const LAYERS = ["rods", "hoops", "bands", "posts", "bars"] as const
type Layer = (typeof LAYERS)[number]

/** What a piece puts in a layer at its distance. Below high quality a tray
 * drawn as a band has no supports. */
function layerOf(
  p: TrayPiece,
  layer: Layer,
  tier: Tier,
  quality: RenderQuality
): number[] {
  if (quality !== "high" && tier === 2 && layer !== "bands") return []
  if (layer === "posts") return p.posts.data
  if (layer === "bars")
    return tier === 2 ? p.bars.data : [...p.bars.data, ...p.plates.data]
  if (layer === "hoops") return tier === 0 ? p.near.hoops.data : []
  if (layer === "bands") return tier === 2 ? p.band.data : []
  return tier === 0 ? p.near.rods.data : tier === 1 ? p.far.data : []
}

function instanced(
  geometry: THREE.BufferGeometry,
  material: THREE.Material,
  capacity: number,
  bounds: THREE.Sphere
): THREE.InstancedMesh {
  const im = new THREE.InstancedMesh(geometry, material, Math.max(1, capacity))
  im.count = 0
  im.boundingSphere = bounds
  // The camera's near plane reads the pieces' boxes instead of one box
  // round every tray in the room (camera-clip.ts).
  im.userData.boxes = []
  return im
}

/**
 * Every tray of the room as wire baskets on their supports, in a handful of
 * draws however many there are (tray-basket.ts places the wires). A piece
 * further off is drawn as rails, then as a band; pieces change over once the camera rests,
 * as the racks do.
 *
 * Clicking selects a tray. The selected one is opened: one side is left
 * off and the basket tints, so you look straight into the run.
 */
export function TrayBaskets({
  plan,
  trays,
  areas,
  walls,
  racks,
  selectedId = null,
  showWalls = true,
  showCeiling = true,
  quality,
  onSelect,
}: Omit<TrayRoom, "openId" | "hide"> & {
  /** Off: the brackets go with the walls, the hangers with the ceiling. */
  showWalls?: boolean
  showCeiling?: boolean
  selectedId?: string | null
  /** Below high: fewer wires, simpler light. */
  quality: RenderQuality
  onSelect?: (trayId: string) => void
}) {
  const afar = roomLook(useTheme().theme === "dark").trayAfar
  const [hovered, setHovered] = useState<string | null>(null)
  const { runs, pieces } = useMemo(
    () =>
      trayPieces({
        plan,
        trays,
        areas,
        walls,
        racks,
        openId: selectedId,
        hide: [
          ...(showWalls ? [] : (["bracket"] as const)),
          ...(showCeiling ? [] : (["hanger"] as const)),
        ],
      }),
    [plan, trays, areas, walls, racks, selectedId, showWalls, showCeiling]
  )
  const shared = useMemo(
    () => ({
      rod: rodGeometry(),
      hoop: hoopGeometry(),
      box: new THREE.BoxGeometry(1, 1, 1),
      steel:
        quality === "high"
          ? new THREE.MeshStandardMaterial({ roughness: 0.45, metalness: 0.15 })
          : new THREE.MeshLambertMaterial(),
      // Drawn into the shadow map only.
      shade: new THREE.MeshBasicMaterial({
        colorWrite: false,
        depthWrite: false,
      }),
      // Not drawn, still under the pointer: by its far side, so that a cable
      // in the tray comes before the tray.
      hit: new THREE.MeshBasicMaterial({
        visible: false,
        side: THREE.BackSide,
      }),
    }),
    [quality]
  )
  useEffect(
    () => () => {
      for (const s of Object.values(shared)) s.dispose()
    },
    [shared]
  )

  const drawn = useMemo(() => {
    const boxes = pieces.map(
      (p) =>
        new THREE.Box3(
          new THREE.Vector3(...p.centre).sub(new THREE.Vector3(...p.half)),
          new THREE.Vector3(...p.centre).add(new THREE.Vector3(...p.half))
        )
    )
    const all = boxes.reduce((a, b) => a.union(b), new THREE.Box3())
    // Room for what hangs under and over the baskets.
    if (!all.isEmpty()) all.expandByScalar(2)
    const sphere = all.getBoundingSphere(new THREE.Sphere())
    const most = (l: Layer) =>
      pieces.reduce(
        (n, p) =>
          n +
          Math.max(
            ...([0, 1, 2] as const).map((t) => layerOf(p, l, t, quality).length)
          ) /
            16,
        0
      )
    const layers = {
      rods: instanced(shared.rod, shared.steel, most("rods"), sphere),
      hoops: instanced(shared.hoop, shared.steel, most("hoops"), sphere),
      bands: instanced(shared.box, shared.steel, most("bands"), sphere),
      posts: instanced(shared.rod, shared.steel, most("posts"), sphere),
      bars: instanced(shared.box, shared.steel, most("bars"), sphere),
    }
    for (const l of LAYERS) layers[l].raycast = () => null
    layers.rods.userData.boxes = boxes
    layers.posts.castShadow = true
    layers.bars.castShadow = true
    // One box per run takes the pointer: aiming at a wire is hopeless.
    const hit = instanced(shared.box, shared.hit, runs.length, sphere)
    // Wires are finer than the shadow map: they would cast a row of specks.
    // A strip as wide as the basket casts one even band instead.
    const shade = instanced(shared.box, shared.shade, runs.length, sphere)
    shade.castShadow = true
    shade.raycast = () => null
    const strip = (r: TrayRun, y: number, h: number, m: Matrices) => {
      const mid = r.len / 2 + (r.ext[1] - r.ext[0]) / 2
      m.placed([r.a[0] + r.u[0] * mid, y, r.a[1] + r.u[1] * mid], r.u, [
        r.len + r.ext[0] + r.ext[1],
        h,
        r.w,
      ])
    }
    const hits = new Matrices()
    const shades = new Matrices()
    for (const r of runs) {
      strip(r, r.y + (r.h - TRAY_H_M) / 2, r.h, hits)
      strip(r, r.y - TRAY_H_M / 2, 0.01, shades)
    }
    hit.instanceMatrix.array.set(hits.data)
    hit.count = hits.count
    shade.instanceMatrix.array.set(shades.data)
    shade.count = shades.count
    return { layers, hit, shade }
  }, [quality, pieces, runs, shared])
  useEffect(
    () => () => {
      for (const l of LAYERS) drawn.layers[l].dispose()
      drawn.hit.dispose()
      drawn.shade.dispose()
    },
    [drawn]
  )

  // Each piece's tier, and whether the buffers still show it.
  const tiers = useRef<Tier[]>([])
  const stale = useRef(true)
  useLayoutEffect(() => {
    stale.current = true
  }, [drawn, hovered, trays, afar])

  useFrame(({ camera }) => {
    const c = camera.position
    let changed = stale.current
    if (changed || !isCameraMoving()) {
      if (tiers.current.length !== pieces.length)
        tiers.current = pieces.map(() => 2)
      pieces.forEach((p, i) => {
        const d = Math.hypot(
          c.x - p.centre[0],
          c.y - p.centre[1],
          c.z - p.centre[2]
        )
        const next = trayTier(d, tiers.current[i], quality)
        if (next !== tiers.current[i]) {
          tiers.current[i] = next
          changed = true
        }
      })
    }
    if (!changed) return
    stale.current = false
    const tint = new THREE.Color()
    for (const l of LAYERS) {
      const im = drawn.layers[l]
      const mats = im.instanceMatrix.array
      const colors = (im.instanceColor ??= new THREE.InstancedBufferAttribute(
        new Float32Array(im.instanceMatrix.count * 3),
        3
      ))
      let n = 0
      pieces.forEach((p, i) => {
        const data = layerOf(p, l, tiers.current[i], quality)
        const id = trays[p.tray].id
        tint.set(
          l === "posts" || l === "bars"
            ? SUPPORT_STEEL
            : id === selectedId
              ? TRAY_SELECTED
              : id === hovered
                ? TRAY_HOVER
                : trays[p.tray].color || (l === "bands" ? afar : TRAY_STEEL)
        )
        mats.set(data, n * 16)
        for (let k = 0; k < data.length / 16; k++, n++)
          colors.setXYZ(n, tint.r, tint.g, tint.b)
      })
      im.count = n
      im.instanceMatrix.needsUpdate = true
      colors.needsUpdate = true
    }
  })

  const trayAt = (e: ThreeEvent<PointerEvent | MouseEvent>) =>
    e.instanceId === undefined ? null : trays[runs[e.instanceId].tray].id

  return (
    <>
      {LAYERS.map((l) => (
        <primitive key={l} object={drawn.layers[l]} />
      ))}
      <primitive object={drawn.shade} />
      <primitive
        object={drawn.hit}
        onClick={
          onSelect
            ? (e: ThreeEvent<MouseEvent>) => {
                const id = trayAt(e)
                if (!id) return
                e.stopPropagation()
                onSelect(id)
              }
            : undefined
        }
        onPointerOver={(e: ThreeEvent<PointerEvent>) => {
          e.stopPropagation()
          setHovered(trayAt(e))
          document.body.style.cursor = "pointer"
        }}
        onPointerOut={() => {
          setHovered(null)
          document.body.style.cursor = ""
        }}
      />
    </>
  )
}
