import { useEffect, useMemo } from "react"
import * as THREE from "three"

import { Matrices } from "./tray-basket"
import type { Strap } from "./tray-lay"

/** Hook-and-loop bands (m): how wide, and how thick. */
const WIDE_M = 0.014
const THICK_M = 0.0012

/** The bands round the bundles in trays with lanes, in one draw. */
export function CableStraps({
  straps,
  dim,
  xray,
}: {
  straps: readonly Strap[]
  dim: boolean
  xray: boolean
}) {
  const mesh = useMemo(() => {
    if (!straps.length) return null
    const m = new Matrices()
    for (const { at, u, radius } of straps) {
      const half = WIDE_M / 2
      m.rod(
        [at[0] - u[0] * half, at[1], at[2] - u[1] * half],
        [at[0] + u[0] * half, at[1], at[2] + u[1] * half],
        radius + THICK_M
      )
    }
    const out = new THREE.InstancedMesh(
      new THREE.CylinderGeometry(1, 1, 1, 20, 1, true),
      new THREE.MeshLambertMaterial({ color: "#26282c" }),
      straps.length
    )
    out.instanceMatrix.array.set(m.data)
    out.computeBoundingSphere()
    out.raycast = () => null
    return out
  }, [straps])
  useEffect(
    () => () => {
      mesh?.geometry.dispose()
      ;(mesh?.material as THREE.Material | undefined)?.dispose()
      mesh?.dispose()
    },
    [mesh]
  )
  // Stepped back or seen through walls, the cables are what matters.
  return mesh && !dim && !xray ? <primitive object={mesh} /> : null
}
