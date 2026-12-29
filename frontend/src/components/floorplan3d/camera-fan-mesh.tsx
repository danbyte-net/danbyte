import { useEffect, useMemo } from "react"
import * as THREE from "three"

import { viewKey } from "@/components/floorplan/camera-view"
import type { CameraView, LensCone } from "@/components/floorplan/camera-view"

import { cellM } from "./world"
import type { ScenePayload } from "./world"

/** Over the area tints (0.003) and their outlines, under the racks. */
const Y = 0.006

/** The sides of a cone from `eye` to the rim of what it sees on the floor,
 * and the lines to its two ends (none round a ring). */
function coneGeometry(
  eye: [number, number, number],
  rim: readonly (readonly [number, number])[],
  view: CameraView,
  c: number
) {
  const pos: number[] = []
  const floor = (p: readonly [number, number]) => [p[0] * c, 0, p[1] * c]
  const face = (a: readonly [number, number], b: readonly [number, number]) =>
    pos.push(...eye, ...floor(a), ...floor(b))
  for (let i = 0; i + 1 < rim.length; i++) face(rim[i], rim[i + 1])
  const ends = view.ring ? [] : [rim[0], rim[rim.length - 1]]
  for (const e of ends) face(view.origin, e)
  const sides = new THREE.BufferGeometry()
  sides.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3))
  const lines = new THREE.BufferGeometry()
  lines.setAttribute(
    "position",
    new THREE.Float32BufferAttribute(
      ends.flatMap((e) => [...eye, ...floor(e)]),
      3
    )
  )
  return { sides, lines }
}

/** A lens's cone in the room: its sides out to where they meet the floor,
 * the ceiling, a wall or its reach, the outline there, and its corners. */
function lensGeometry({ lens, rim, corners }: LensCone) {
  const pos: number[] = []
  const line: number[] = []
  const n = rim.length
  for (let i = 0; i < n; i++) {
    const [a, b] = [rim[i], rim[(i + 1) % n]]
    pos.push(...lens.eye, ...a, ...b)
    line.push(...a, ...b)
  }
  for (const i of corners) line.push(...lens.eye, ...rim[i])
  const sides = new THREE.BufferGeometry()
  sides.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3))
  const lines = new THREE.BufferGeometry()
  lines.setAttribute("position", new THREE.Float32BufferAttribute(line, 3))
  return { sides, lines }
}

/** A lens's piece of floor, near edge and all: not a fan from one point. */
function floorShape(pts: readonly (readonly [number, number])[], c: number) {
  const flat = pts.map(([x, y]) => new THREE.Vector2(x * c, y * c))
  const tri = THREE.ShapeUtils.triangulateShape(flat, [])
  const g = new THREE.BufferGeometry()
  g.setAttribute(
    "position",
    new THREE.Float32BufferAttribute(
      flat.flatMap((p) => [p.x, 0, p.y]),
      3
    )
  )
  g.setIndex(tri.flat())
  return g
}

/**
 * The cameras' views on the 3D floor, as the 2D plan draws them: each
 * camera's visible area - its cone (or ring) cut short by the walls - as a
 * flat translucent fan in its colour with a dashed edge. A view is
 * star-shaped round its apex, so a fan of triangles from it fills it
 * exactly. A camera that hangs (`eyes`, by tile) also shows the cone from
 * where it is down to that area. A lens's cone is its true one
 * (lens-view.ts), from the lens. Never picked: clicks go through to the
 * floor and the racks.
 */
export function CameraFanMeshes({
  plan,
  views,
  eyes,
}: {
  plan: ScenePayload["plan"]
  views: readonly CameraView[]
  /** Where each hanging camera's cone starts (mount-pose `cameraEye`). */
  eyes?: ReadonlyMap<string, [number, number, number]>
}) {
  const c = cellM(plan)
  const built = useMemo(
    () =>
      views
        .filter((v) => v.polygon.length >= 3 || v.cone)
        .map((v) => {
          if (v.part != null)
            return {
              id: viewKey(v),
              color: v.color,
              ring: v.ring,
              fan: floorShape(v.polygon, c),
              edge: new THREE.BufferGeometry().setFromPoints(
                v.polygon.map(([x, y]) => new THREE.Vector3(x * c, 0, y * c))
              ),
              cone: v.cone ? lensGeometry(v.cone) : null,
            }
          const pts = v.polygon
          const pos: number[] = []
          const [ox, oy] = v.origin
          // A sector's outline starts at its apex: fan over the rest. A
          // ring fans from the apex all the way round.
          const rim = v.ring ? [...pts, pts[0]] : pts.slice(1)
          for (let i = 0; i + 1 < rim.length; i++) {
            pos.push(ox * c, 0, oy * c)
            pos.push(rim[i][0] * c, 0, rim[i][1] * c)
            pos.push(rim[i + 1][0] * c, 0, rim[i + 1][1] * c)
          }
          const fan = new THREE.BufferGeometry()
          fan.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3))
          const edge = new THREE.BufferGeometry().setFromPoints(
            pts.map(([x, y]) => new THREE.Vector3(x * c, 0, y * c))
          )
          const eye = eyes?.get(v.id)
          const cone = eye ? coneGeometry(eye, rim, v, c) : null
          return {
            id: viewKey(v),
            color: v.color,
            ring: v.ring,
            fan,
            edge,
            cone,
          }
        }),
    [views, c, eyes]
  )
  useEffect(
    () => () => {
      for (const b of built) {
        b.fan.dispose()
        b.edge.dispose()
        b.cone?.sides.dispose()
        b.cone?.lines.dispose()
      }
    },
    [built]
  )
  return (
    <group position={[0, Y, 0]}>
      {built.map((b) => (
        <group key={b.id}>
          <mesh geometry={b.fan} renderOrder={3} raycast={() => null}>
            <meshBasicMaterial
              color={b.color}
              transparent
              opacity={b.ring ? 0.12 : 0.18}
              toneMapped={false}
              side={THREE.DoubleSide}
              depthWrite={false}
              polygonOffset
              polygonOffsetFactor={-3}
              polygonOffsetUnits={-6}
            />
          </mesh>
          <lineLoop
            geometry={b.edge}
            renderOrder={3}
            raycast={() => null}
            onUpdate={(l: THREE.LineLoop) => l.computeLineDistances()}
          >
            <lineDashedMaterial
              color={b.color}
              transparent
              opacity={0.7}
              dashSize={0.2}
              gapSize={0.15}
              toneMapped={false}
              depthWrite={false}
            />
          </lineLoop>
          {b.cone && (
            <>
              <mesh
                geometry={b.cone.sides}
                renderOrder={3}
                raycast={() => null}
              >
                <meshBasicMaterial
                  color={b.color}
                  transparent
                  opacity={0.06}
                  toneMapped={false}
                  side={THREE.DoubleSide}
                  depthWrite={false}
                />
              </mesh>
              <lineSegments
                geometry={b.cone.lines}
                renderOrder={3}
                raycast={() => null}
              >
                <lineBasicMaterial
                  color={b.color}
                  transparent
                  opacity={0.45}
                  toneMapped={false}
                  depthWrite={false}
                />
              </lineSegments>
            </>
          )}
        </group>
      ))}
    </group>
  )
}
