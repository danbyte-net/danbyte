import type { ReactNode } from "react"
import * as THREE from "three"

import type { DeviceFloorPose } from "@/lib/api"
import type { V3 } from "@/lib/model-ports"
import { deviceMountFrame, turnedOut } from "@/components/floorplan/mount-frame"
import type {
  HungDevice,
  MountFrame,
  Size,
} from "@/components/floorplan/mount-frame"
import type { Vec3 } from "@/components/floorplan/vec"

import { sharedBox } from "./device-mesh"
import { frameMatrix } from "./mount-pose"

/**
 * One device in the viewer's 3D view as it hangs on its floor plan: turned
 * as the room turns it, a piece of the wall or ceiling behind it and its
 * pole, drawn no longer than the device is large. The straight views stay
 * on the device itself.
 */
export interface Hung {
  /** From the device's upright frame to the viewer's. */
  matrix: THREE.Matrix4
  /** The turned device and what holds it: its box stands on the origin. */
  size: V3
  /** Looks down: seen from below. */
  below: boolean
  plate: { at: V3; size: V3 } | null
  pole: { at: V3; length: number; radius: number } | null
}

const AHEAD: Vec3 = [0, 0, -1]
const UP: Vec3 = [0, 1, 0]
const DOWN: Vec3 = [0, -1, 0]

function kindOf(pose: DeviceFloorPose): MountFrame["kind"] {
  if (pose.mount === "wall") return "wall"
  if (pose.mount === "ceiling") return "ceiling"
  return pose.mount_side === "left" || pose.mount_side === "right"
    ? "tray-side"
    : "tray-under"
}

/** How a device of upright size `size` hangs; null when it stands. */
export function hungPose(
  pose: DeviceFloorPose | null | undefined,
  size: V3,
  dev: HungDevice = { u_height: 0 }
): Hung | null {
  if (!pose?.mount || pose.mount === "floor") return null
  const kind = kindOf(pose)
  const below = kind === "ceiling" || kind === "tray-under"
  const out = below ? DOWN : AHEAD
  const tilt = ((pose.mount_tilt || 0) * Math.PI) / 180
  const body: Size = { w: size[0], h: size[1], d: size[2] }
  const large = Math.max(...size)
  const drop = below ? Math.min((pose.mount_drop_mm ?? 0) / 1000, large) : 0
  const spot: MountFrame = {
    kind,
    fixed: [0, 0, 0],
    at: [0, -drop, 0],
    out,
    ...turnedOut(out, below ? AHEAD : UP, below, tilt),
    pole: drop,
    tilt,
  }
  const matrix = frameMatrix(deviceMountFrame(spot, dev, body))
  const box = new THREE.Box3(
    new THREE.Vector3(-body.w / 2, 0, -body.d / 2),
    new THREE.Vector3(body.w / 2, body.h, body.d / 2)
  ).applyMatrix4(matrix)
  // A wall or a ceiling reaches past the device; a tray is not drawn.
  let plate: Hung["plate"] = null
  if (pose.mount !== "tray") {
    const thick = large * 0.05
    const own = box.getSize(new THREE.Vector3()).addScalar(large * 0.7)
    const mid = box.getCenter(new THREE.Vector3())
    if (below) mid.y = thick / 2
    else mid.z = thick / 2
    const wide: V3 = below ? [own.x, thick, own.z] : [own.x, own.y, thick]
    plate = { at: mid.toArray(), size: wide }
    box.union(
      new THREE.Box3().setFromCenterAndSize(mid, new THREE.Vector3(...wide))
    )
  }
  const lift = box.getCenter(new THREE.Vector3()).negate().setY(-box.min.y)
  const lifted = (p: V3): V3 => new THREE.Vector3(...p).add(lift).toArray()
  return {
    matrix: new THREE.Matrix4()
      .makeTranslation(lift.x, lift.y, lift.z)
      .multiply(matrix),
    size: box.getSize(new THREE.Vector3()).toArray(),
    below,
    plate: plate && { at: lifted(plate.at), size: plate.size },
    pole:
      drop > 1e-3
        ? { at: lifted([0, -drop / 2, 0]), length: drop, radius: 0.0125 }
        : null,
  }
}

/** The device, turned to how it hangs, and what holds it. */
export function HungStand({
  hung,
  children,
}: {
  hung: Hung | null
  children: ReactNode
}) {
  const at = new THREE.Vector3()
  const turn = new THREE.Quaternion()
  hung?.matrix.decompose(at, turn, new THREE.Vector3())
  return (
    <>
      <group position={at} quaternion={turn}>
        {children}
      </group>
      {hung?.plate && (
        <mesh
          position={hung.plate.at}
          geometry={sharedBox(...hung.plate.size)}
          receiveShadow
          raycast={() => null}
        >
          <meshStandardMaterial color="#d4d4d8" roughness={0.9} />
        </mesh>
      )}
      {hung?.pole && (
        <mesh position={hung.pole.at} castShadow raycast={() => null}>
          <cylinderGeometry
            args={[hung.pole.radius, hung.pole.radius, hung.pole.length, 20]}
          />
          <meshStandardMaterial
            color="#a1a1aa"
            roughness={0.45}
            metalness={0.5}
          />
        </mesh>
      )}
    </>
  )
}
