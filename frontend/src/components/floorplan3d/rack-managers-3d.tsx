import { useLayoutEffect, useMemo, useRef, useState } from "react"
import { Html } from "@react-three/drei"
import { useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import * as THREE from "three"

import { EAR_PLATE_MM } from "@/lib/rack-mount"
import { useLidsChoice } from "@/lib/lids-pref"
import { LID_COVER } from "@/lib/port-covers"
import { lidShown, unitsText } from "@/lib/rack-pathways"

import {
  DEVICE_EDGE,
  DEVICE_SELECTED,
  sharedBox,
  sharedEdges,
} from "./device-mesh"
import { KeepInView } from "./keep-in-view"
import {
  fullText,
  managerLoads,
  managerPlaceM,
  rackManagers,
} from "./rack-managers"
import type { RackManager } from "./rack-managers"
import { RackModelInstances, useSlotModels } from "./rack-model-draw"
import type { ModelSlot, RackModelDraw } from "./rack-model-draw"
import { rackFrameWidthM, rackToWorld } from "./rack-models"
import type { ModelBudget } from "./rack-models"
import { fillColor } from "./way-geometry"
import { TRANSPARENT_ORDER } from "./world"
import type { SceneModel, SceneRack } from "./world"

// A rack's horizontal cable managers (rack-managers): each its accessory
// type's 3D model where it is near enough for one, else a plain plate of
// its units, so a manager always shows. The models share the devices'
// machinery (rack-model-draw): instanced, loaded and dropped by their size
// on screen, out of the room's triangle budget. They have no far copy, so
// further off they are plates.

const PLATE_M = EAR_PLATE_MM / 1000
const PLATE_COLOR = "#2c2c30"
const GHOST = 0.12
/** The fill strip on a manager's ear (m). */
const FILL_W = 0.012

/** A part stands by its origin: the bottom middle of the front of its ears
 * (spec §14). `fit.position` is where its recentred copy has that origin. */
export function managerPose(
  place: { y: number; z: number },
  rear: boolean,
  origin: { x?: number; y?: number; z: number }
): { position: [number, number, number]; rotY: number } {
  const [ox, oy, oz] = [origin.x ?? 0, origin.y ?? 0, origin.z]
  // The fit has turned its front to -Z, the rack's own.
  return rear
    ? { position: [ox, place.y - oy, place.z + oz], rotY: Math.PI }
    : { position: [-ox, place.y - oy, place.z - oz], rotY: 0 }
}

export const partModel = (url: string): SceneModel => ({
  url,
  far_url: null,
  source: "type",
  fit: "native",
  up: "y",
  front: "+z",
})

/** The managers of a rack and what each draws. */
export function useManagerModels({
  owner,
  rack,
  depthM,
  centre,
  rotY,
  active,
  skip,
  budget,
}: {
  owner: string
  rack: SceneRack
  depthM: number
  centre: readonly [number, number]
  rotY: number
  /** The rack is in its detail tier. */
  active: boolean
  /** Those that stay plates (focus-ghosted). */
  skip: (id: string) => boolean
  budget: ModelBudget
}): {
  managers: readonly RackManager[]
  draws: ReadonlyMap<string, RackModelDraw>
} {
  const managers = useMemo(() => rackManagers(rack), [rack])
  const slots = useMemo<ModelSlot[]>(() => {
    if (!active) return []
    const width = rackFrameWidthM(rack)
    return managers.flatMap((m) => {
      const url = m.part?.model_url
      if (!url || skip(m.id)) return []
      const place = managerPlaceM(rack, m, depthM)
      const at = rackToWorld(centre, rotY, [0, place.y + place.h / 2, place.z])
      return [
        {
          id: m.id,
          model: partModel(url),
          sphere: new THREE.Sphere(
            new THREE.Vector3(...at),
            Math.hypot(width, place.h) / 2
          ),
          face: width,
          fullOnly: true,
          target: {},
          pose: (_size, origin) => managerPose(place, m.rear, origin),
        },
      ]
    })
  }, [active, managers, skip, rack, depthM, centre, rotY])
  const draws = useSlotModels({ owner: `${owner}:managers`, slots, budget })
  return { managers, draws }
}

export function RackManagers({
  rack,
  depthM,
  managers,
  draws,
  cables,
  fill,
  selectedId,
  focusId,
  interactive,
  onSelect,
  onZoomTo,
}: {
  rack: SceneRack
  depthM: number
  managers: readonly RackManager[]
  draws: ReadonlyMap<string, RackModelDraw>
  /** How the view shows cables. */
  cables: "show" | "ghost" | "hide"
  /** The fill overlay is on. */
  fill: boolean
  selectedId: string | null
  /** What the view is focused on in this rack; everything else ghosts. */
  focusId: string | null
  /** Near enough to point at. */
  interactive: boolean
  onSelect: (id: string) => void
  onZoomTo: (m: RackManager) => void
}) {
  const loads = useMemo(() => managerLoads(rack, managers), [rack, managers])
  const width = rackFrameWidthM(rack)
  const lidsChoice = useLidsChoice()
  const lids = useMemo(
    () =>
      Object.fromEntries(
        managers
          .filter((m) => !lidShown(m.pathway.lid, cables, lidsChoice))
          .map((m) => [
            m.id,
            { leds: {}, bays: {}, locate: null, covers: [LID_COVER] },
          ])
      ),
    [managers, cables, lidsChoice]
  )
  const ghosted = (id: string) =>
    focusId != null && focusId !== id && selectedId !== id
  const plates = managers.filter((m) => !draws.has(m.id))
  if (managers.length === 0) return null
  return (
    <group>
      <Plates
        rack={rack}
        depthM={depthM}
        managers={plates.filter((m) => !ghosted(m.id))}
      />
      <Plates
        rack={rack}
        depthM={depthM}
        managers={plates.filter((m) => ghosted(m.id))}
        ghost
      />
      <RackModelInstances draws={draws} leds={lids} />
      {interactive &&
        managers.map((m) => {
          const load = loads.get(m.id)!
          return (
            <ManagerHit
              key={m.id}
              m={m}
              width={width}
              place={managerPlaceM(rack, m, depthM)}
              share={load.share}
              cables={load.ways.length}
              fill={fill && !ghosted(m.id)}
              selected={selectedId === m.id}
              ghosted={ghosted(m.id)}
              onSelect={() => onSelect(m.id)}
              onZoomTo={() => onZoomTo(m)}
            />
          )
        })}
    </group>
  )
}

const _m = new THREE.Matrix4()

/** Plain plates in the managers' units, in one draw call. */
function Plates({
  rack,
  depthM,
  managers,
  ghost = false,
}: {
  rack: SceneRack
  depthM: number
  managers: readonly RackManager[]
  ghost?: boolean
}) {
  const ref = useRef<THREE.InstancedMesh>(null)
  const invalidate = useThree((s) => s.invalidate)
  useLayoutEffect(() => {
    const im = ref.current
    if (!im) return
    const w = rackFrameWidthM(rack)
    managers.forEach((m, i) => {
      const p = managerPlaceM(rack, m, depthM)
      _m.makeScale(w, p.h - 0.0008, PLATE_M)
      _m.setPosition(0, p.y + p.h / 2, p.z + ((m.rear ? -1 : 1) * PLATE_M) / 2)
      im.setMatrixAt(i, _m)
    })
    im.instanceMatrix.needsUpdate = true
    im.computeBoundingSphere()
    invalidate()
  })
  if (managers.length === 0) return null
  return (
    <instancedMesh
      ref={ref}
      args={[undefined, undefined, managers.length]}
      raycast={() => null}
      receiveShadow={!ghost}
      renderOrder={ghost ? TRANSPARENT_ORDER.ghost : 0}
    >
      <boxGeometry args={[1, 1, 1]} />
      <meshStandardMaterial
        color={PLATE_COLOR}
        roughness={0.6}
        metalness={0.3}
        transparent={ghost}
        opacity={ghost ? GHOST : 1}
        depthWrite={!ghost}
      />
    </instancedMesh>
  )
}

/** One manager's own: the box the pointer hits, its outline, its fill strip
 * and its card while pointed at. The box is only as deep as the plate, so a
 * cable in front of it is still picked. */
function ManagerHit({
  m,
  width,
  place,
  share,
  cables,
  fill,
  selected,
  ghosted,
  onSelect,
  onZoomTo,
}: {
  m: RackManager
  width: number
  place: { y: number; h: number; z: number }
  share: number
  cables: number
  fill: boolean
  selected: boolean
  ghosted: boolean
  onSelect: () => void
  onZoomTo: () => void
}) {
  const [hovered, setHovered] = useState(false)
  const back = m.rear ? -1 : 1
  const depth = PLATE_M + 0.002
  const stop = (e: ThreeEvent<MouseEvent>) => e.stopPropagation()
  return (
    <group
      position={[0, place.y + place.h / 2, place.z + (back * PLATE_M) / 2]}
      onClick={(e) => {
        stop(e)
        onSelect()
      }}
      onDoubleClick={(e) => {
        stop(e)
        onZoomTo()
      }}
      onPointerOver={(e) => {
        e.stopPropagation()
        setHovered(true)
        document.body.style.cursor = "pointer"
      }}
      onPointerOut={() => {
        setHovered(false)
        document.body.style.cursor = ""
      }}
    >
      <mesh geometry={sharedBox(width, place.h, depth)}>
        <meshBasicMaterial colorWrite={false} depthWrite={false} />
      </mesh>
      {fill && (
        <mesh
          position={[(width - FILL_W) / 2, 0, -back * (PLATE_M / 2 + 0.0015)]}
          raycast={() => null}
        >
          <boxGeometry args={[FILL_W, place.h - 0.004, 0.001]} />
          <meshStandardMaterial color={fillColor(share)} roughness={0.6} />
        </mesh>
      )}
      {(selected || (hovered && !ghosted)) && (
        <lineSegments
          geometry={sharedEdges(width, place.h, depth)}
          raycast={() => null}
        >
          <lineBasicMaterial
            color={selected ? DEVICE_SELECTED : DEVICE_EDGE}
            transparent={!selected}
            opacity={selected ? 1 : 0.5}
          />
        </lineSegments>
      )}
      {hovered && !selected && (
        <Html
          position={[-width / 2, 0, 0]}
          zIndexRange={[20, 0]}
          style={{ pointerEvents: "none" }}
        >
          <KeepInView>
            <div className="ml-3 -translate-y-1/2 rounded-md border border-border bg-popover/95 px-2 py-1.5 text-[11px] whitespace-nowrap text-popover-foreground shadow-md">
              <div className="font-semibold">{m.pathway.label}</div>
              <div className="num text-muted-foreground">
                {unitsText(m.pathway)} · {cables}{" "}
                {cables === 1 ? "cable" : "cables"} · {fullText(share)}
              </div>
            </div>
          </KeepInView>
        </Html>
      )}
    </group>
  )
}
