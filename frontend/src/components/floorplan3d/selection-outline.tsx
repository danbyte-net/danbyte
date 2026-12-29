import { useMemo } from "react"
import { Line } from "@react-three/drei"
import * as THREE from "three"

/** The selection blue, everywhere in 3D. */
export const SELECTION_COLOR = "#0ea5e9"

/** How far outside the box the outline runs, so it never lies in a face (m). */
const GROW_M = 0.006

/**
 * What is selected, said by a thin line round it: its own colour, its
 * devices and their ports stay as they are. Two pixels wide at any distance.
 * Stands on the floor of the group it is in, `h` high.
 */
export function SelectionOutline({
  w,
  h,
  d,
}: {
  w: number
  h: number
  d: number
}) {
  const points = useMemo(() => {
    const box = new THREE.BoxGeometry(
      w + GROW_M * 2,
      h + GROW_M,
      d + GROW_M * 2
    )
    const edges = new THREE.EdgesGeometry(box)
    const at = edges.getAttribute("position")
    const out: THREE.Vector3[] = []
    for (let i = 0; i < at.count; i++)
      out.push(new THREE.Vector3().fromBufferAttribute(at, i))
    box.dispose()
    edges.dispose()
    return out
  }, [w, h, d])
  return (
    <Line
      points={points}
      segments
      color={SELECTION_COLOR}
      lineWidth={2}
      toneMapped={false}
      position={[0, (h + GROW_M) / 2, 0]}
      raycast={() => null}
    />
  )
}
