import { useEffect, useMemo } from "react"
import * as THREE from "three"

import { useTheme } from "@/components/theme-provider"

import {
  WALL_THICKNESS_M,
  cellToWorld,
  mm,
  wallSegmentsWithOpenings,
} from "./world"
import type { ScenePayload, SceneWall } from "./world"

import { materialColor } from "@/lib/building-materials"

import { surfaceMaterial } from "./building-material"
import { roomLook } from "./room-look"
import { SELECTION_COLOR } from "./selection-outline"

/** X-ray default: lighter than the floor slab. A 0.15-alpha ghost of the
 * floor's own hex composites to the floor's own color - literally invisible
 * on the dark theme - so the ghost gets a tint the ground doesn't have. */
const GHOST_COLOR = "#52525b"

/**
 * One wall polyline as solid boxes with door gaps and lintels - the 3D read
 * of what Structure mode drew. Never edited here (owner's rule: build in 2D,
 * view in 3D) and never animated, so the demand frameloop never ticks for a
 * wall. A solid wall is a navigation target only: a click selects the whole
 * polyline, a double-click frames it. A ghost wall (x-ray) catches nothing,
 * so the racks seen through it stay clickable. Spans extend half a
 * thickness at each end to close the corner joints of a multi-segment run.
 *
 * X-ray ghosts walls (the room's one transparency convention); every other
 * shell mode leaves them at full height - a knee-cap variant shipped once
 * and read as "my walls broke", so the Walls toggle is the way to clear
 * the view instead.
 */
export function WallMesh({
  plan,
  wall,
  mode = "solid",
  selected = false,
  onPick,
}: {
  plan: ScenePayload["plan"]
  wall: SceneWall
  mode?: "solid" | "ghost"
  selected?: boolean
  /** Clicked (`frame` false) or double-clicked (`frame` true). */
  onPick?: (frame: boolean) => void
}) {
  const heightM = mm(wall.height_mm ?? plan.ceiling_mm)
  const boxes = useMemo(
    () => wallSegmentsWithOpenings(wall.points, wall.openings, heightM),
    [wall.points, wall.openings, heightM]
  )
  // Walls are structure, not signal: light in an architectural model, with
  // a fine edge line so a corner reads without heavy shading.
  const look = roomLook(useTheme().theme === "dark")
  const color = materialColor(wall.color, wall.material)
  const tint = color ?? look.wall
  const thick = wall.thickness_mm ? wall.thickness_mm / 1000 : WALL_THICKNESS_M
  const ghost = mode === "ghost"
  // One box and edge outline per span, built once per wall shape. A box's
  // own x and y are the place along the wall and over the floor, so that the
  // texture runs on past a door and over it.
  const spans = useMemo(
    () =>
      boxes.map((b) => {
        const [x0, z0] = cellToWorld(plan, b.x0, b.z0)
        const [x1, z1] = cellToWorld(plan, b.x1, b.z1)
        const len = Math.hypot(x1 - x0, z1 - z0)
        if (len < 1e-6) return null
        const along =
          ((x0 + x1) * (x1 - x0) + (z0 + z1) * (z1 - z0)) / (2 * len)
        const up = (b.y0 + b.y1) / 2
        const box = new THREE.BoxGeometry(len + thick, b.y1 - b.y0, thick)
        const edges = new THREE.EdgesGeometry(box)
        box.translate(along, up, 0)
        edges.translate(along, up, 0)
        const rot = -Math.atan2(z1 - z0, x1 - x0)
        const at: [number, number, number] = [
          (x0 + x1) / 2 - Math.cos(rot) * along,
          0,
          (z0 + z1) / 2 + Math.sin(rot) * along,
        ]
        return { box, edges, rot, at }
      }),
    [boxes, plan, thick]
  )
  useEffect(
    () => () =>
      spans.forEach((s) => {
        s?.box.dispose()
        s?.edges.dispose()
      }),
    [spans]
  )
  const texture = ghost ? null : (wall.material?.texture ?? null)
  const surface = useMemo(
    () => (texture ? surfaceMaterial(texture, tint) : null),
    [texture, tint]
  )
  useEffect(() => () => surface?.dispose(), [surface])
  const clear = texture === "glass"
  const pickable = !ghost && !!onPick
  return (
    <group
      onClick={
        pickable
          ? (e) => {
              e.stopPropagation()
              onPick(false)
            }
          : undefined
      }
      onDoubleClick={
        pickable
          ? (e) => {
              e.stopPropagation()
              onPick(true)
            }
          : undefined
      }
    >
      {spans.map((s, i) => {
        if (!s) return null
        return (
          <mesh
            // Keyed by mode: a ghost's no-op raycast is never diffed back
            // to the default in place (see the material note below).
            key={`${ghost ? "g" : "s"}${i}`}
            geometry={s.box}
            position={s.at}
            rotation={[0, s.rot, 0]}
            raycast={ghost ? () => null : undefined}
            castShadow={!ghost && !clear}
            receiveShadow={!ghost}
          >
            {/* ONE material element, keyed by mode, every mode-dependent prop
                explicit. A solid/ghost ternary of the same element type is
                diffed IN PLACE, and r3f resets the removed props to 0 - not
                their defaults (three's material constructors take an arg, so
                the default-restore path never runs). transparent=0 then fails
                both of three's strict ===true/===false checks: opaque render
                list, alpha 0 - walls vanished until a recompile with luckier
                state. The key remounts a fresh material so the shader's
                OPAQUE define always matches the mode. */}
            {surface ? (
              <primitive key="surface" object={surface} attach="material" />
            ) : (
              <meshStandardMaterial
                key={ghost ? "ghost" : "solid"}
                color={ghost && !color ? GHOST_COLOR : tint}
                roughness={0.92}
                transparent={ghost}
                opacity={ghost ? 0.3 : 1}
                depthWrite={!ghost}
              />
            )}
            {!ghost && (
              <lineSegments geometry={s.edges} raycast={() => null}>
                <lineBasicMaterial
                  color={selected ? SELECTION_COLOR : look.wallEdge}
                  transparent
                  opacity={selected ? 1 : 0.7}
                />
              </lineSegments>
            )}
          </mesh>
        )
      })}
    </group>
  )
}
