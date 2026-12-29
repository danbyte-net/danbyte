import { useLayoutEffect, useMemo, useRef } from "react"
import { useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import * as THREE from "three"

import { isMounted } from "../floorplan/mounting"

import {
  sharedBox,
  sharedEdges,
  DEVICE_EDGE,
  DEVICE_SELECTED,
} from "./device-mesh"
import {
  PLATE_T_M,
  deviceMountMatrix,
  lieOf,
  isPlainCamera,
  mountBody,
  mountLabelAt,
  mountSpot,
  standoffM,
} from "./mount-pose"
import { cameraDome } from "./mount-dome"
import type { MountSpot } from "./mount-pose"
import { TextSprite } from "./text-sprite"
import { TRANSPARENT_ORDER, sceneTileName } from "./world"
import type { ScenePayload, SceneTile } from "./world"

/** A pole's and its flange's radius, and the flange's thickness (m). */
const POLE_R_M = 0.0125
const FLANGE_R_M = 0.045
const FLANGE_T_M = 0.006
/** The clip plate under a tray, and the one on its side (m). */
const PLATE_M = 0.15
const SIDE_PLATE_H_M = 0.1
const STEEL = "#a1a1aa"

const UP = new THREE.Vector3(0, 1, 0)

/** A round bar from `a` along `dir`. */
function rod(a: THREE.Vector3, dir: THREE.Vector3, len: number, r: number) {
  return new THREE.Matrix4().compose(
    a.clone().addScaledVector(dir, len / 2),
    new THREE.Quaternion().setFromUnitVectors(UP, dir),
    new THREE.Vector3(r, len, r)
  )
}

/** What holds the hanging devices, as unit boxes and unit cylinders: the
 * clip plate at a tray, a pole with a flange at its top, and a short stub
 * behind a tilted device. */
export function mountHardware(items: { spot: MountSpot; standoff: number }[]): {
  boxes: THREE.Matrix4[]
  rods: THREE.Matrix4[]
} {
  const boxes: THREE.Matrix4[] = []
  const rods: THREE.Matrix4[] = []
  for (const { spot, standoff } of items) {
    const onTray = spot.kind === "tray-under" || spot.kind === "tray-side"
    let from = spot.fixed.clone()
    if (onTray) {
      const side = spot.kind === "tray-side"
      const along = side
        ? new THREE.Vector3().crossVectors(UP, spot.out)
        : new THREE.Vector3(spot.top.x, 0, spot.top.z).normalize()
      const across = new THREE.Vector3().crossVectors(along, spot.out)
      boxes.push(
        new THREE.Matrix4()
          .makeBasis(along, across, spot.out)
          .scale(
            new THREE.Vector3(
              PLATE_M,
              side ? SIDE_PLATE_H_M : PLATE_M,
              PLATE_T_M
            )
          )
          .setPosition(from.clone().addScaledVector(spot.out, PLATE_T_M / 2))
      )
      from = from.addScaledVector(spot.out, PLATE_T_M)
    }
    if (spot.pole > 0) {
      const len = from.distanceTo(spot.at)
      rods.push(rod(from, spot.out, FLANGE_T_M, FLANGE_R_M))
      if (len > 1e-4) rods.push(rod(from, spot.out, len, POLE_R_M))
    }
    if (standoff > 1e-4)
      rods.push(rod(spot.at, spot.out, standoff, POLE_R_M * 1.4))
  }
  return { boxes, rods }
}

function Parts({
  matrices,
  geometry,
}: {
  matrices: THREE.Matrix4[]
  geometry: THREE.BufferGeometry
}) {
  const ref = useRef<THREE.InstancedMesh>(null)
  const invalidate = useThree((s) => s.invalidate)
  useLayoutEffect(() => {
    const im = ref.current
    if (!im) return
    matrices.forEach((m, i) => im.setMatrixAt(i, m))
    im.instanceMatrix.needsUpdate = true
    im.computeBoundingSphere()
    invalidate()
  }, [matrices, invalidate])
  if (!matrices.length) return null
  return (
    <instancedMesh
      key={matrices.length}
      ref={ref}
      args={[geometry, undefined, matrices.length]}
      castShadow
      receiveShadow
      raycast={() => null}
    >
      <meshStandardMaterial color={STEEL} roughness={0.45} metalness={0.5} />
    </instancedMesh>
  )
}

const BOX = new THREE.BoxGeometry(1, 1, 1)
const ROD = new THREE.CylinderGeometry(1, 1, 1, 20)

/** The room's hanging devices' hardware, and a plain body for the hanging
 * tiles that link no device yet. Never picked, but for those bodies. */
export function MountsLayer({
  scene,
  tiles,
  showNames,
  selectedId,
  ghosted,
  onSelect,
}: {
  scene: ScenePayload
  tiles: readonly SceneTile[]
  showNames: boolean
  selectedId: string | null
  ghosted: (tileId: string) => boolean
  onSelect: (tileId: string, at: { x: number; y: number }) => void
}) {
  const hung = useMemo(
    () =>
      tiles.flatMap((tile) => {
        const spot = isMounted(tile) ? mountSpot(scene, tile) : null
        if (!spot) return []
        const size = mountBody(tile)
        const lie = lieOf(tile.device ?? null, size, spot.kind)
        return [{ tile, spot, size, standoff: standoffM(spot, size, lie) }]
      }),
    [scene, tiles]
  )
  const { boxes, rods } = useMemo(() => mountHardware(hung), [hung])
  return (
    <>
      <Parts matrices={boxes} geometry={BOX} />
      <Parts matrices={rods} geometry={ROD} />
      {hung
        .filter((x) => !x.tile.device)
        .map(({ tile, spot, size }) => (
          <PlainBody
            key={tile.id}
            tile={tile}
            spot={spot}
            size={size}
            showName={showNames}
            selected={selectedId === tile.id}
            ghosted={ghosted(tile.id)}
            onSelect={(at) => onSelect(tile.id, at)}
          />
        ))}
    </>
  )
}

function PlainBody({
  tile,
  spot,
  size,
  showName,
  selected,
  ghosted,
  onSelect,
}: {
  tile: SceneTile
  spot: MountSpot
  size: { w: number; h: number; d: number }
  showName: boolean
  selected: boolean
  ghosted: boolean
  onSelect: (at: { x: number; y: number }) => void
}) {
  const at = new THREE.Vector3()
  const turn = new THREE.Quaternion()
  deviceMountMatrix(spot, null, size).decompose(at, turn, new THREE.Vector3())
  const name = sceneTileName(tile)
  const dome = isPlainCamera(tile) ? cameraDome() : null
  return (
    <>
      <group
        position={at}
        quaternion={turn}
        onClick={(e: ThreeEvent<MouseEvent>) => {
          e.stopPropagation()
          onSelect({ x: e.nativeEvent.offsetX, y: e.nativeEvent.offsetY })
        }}
        onPointerOver={(e) => {
          e.stopPropagation()
          document.body.style.cursor = "pointer"
        }}
        onPointerOut={() => {
          document.body.style.cursor = ""
        }}
      >
        <mesh
          position={[0, size.h / 2, 0]}
          geometry={dome ? dome.solid : sharedBox(size.w, size.h, size.d)}
          renderOrder={TRANSPARENT_ORDER.ghost}
        >
          <meshStandardMaterial
            color={tile.color || "#71717a"}
            transparent
            opacity={ghosted ? 0.12 : 0.6}
            roughness={0.7}
            depthWrite={false}
          />
        </mesh>
        <lineSegments
          position={[0, size.h / 2, 0]}
          geometry={dome ? dome.edges : sharedEdges(size.w, size.h, size.d)}
          raycast={() => null}
        >
          <lineBasicMaterial color={selected ? DEVICE_SELECTED : DEVICE_EDGE} />
        </lineSegments>
      </group>
      {name && showName && !ghosted && (
        <TextSprite
          text={name}
          heightM={0.12}
          position={mountLabelAt(spot, size).toArray()}
        />
      )}
    </>
  )
}
