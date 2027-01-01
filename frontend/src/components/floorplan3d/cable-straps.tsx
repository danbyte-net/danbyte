import { useEffect, useMemo } from "react"
import * as THREE from "three"

import { strapGeometry } from "./strap-geometry"
import type { Strap } from "./tray-lay"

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
    const out = new THREE.Mesh(
      strapGeometry(straps),
      new THREE.MeshLambertMaterial({ color: "#33363b" })
    )
    out.raycast = () => null
    return out
  }, [straps])
  useEffect(
    () => () => {
      mesh?.geometry.dispose()
      mesh?.material.dispose()
    },
    [mesh]
  )
  // Stepped back or seen through walls, the cables are what matters.
  return mesh && !dim && !xray ? <primitive object={mesh} /> : null
}
