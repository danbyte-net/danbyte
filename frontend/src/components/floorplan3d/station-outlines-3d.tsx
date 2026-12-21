import { useMemo } from "react"
import { useNavigate } from "@tanstack/react-router"
import { Line } from "@react-three/drei"

import type { PlacedDevice } from "./cabinet-geometry"
import { FaceLabel } from "./text-sprite"

/** The station outline's ink: the app's primary blue, as the 2D tab. */
export const STATION_OUTLINE_COLOR = "#2563eb"
/** Round the modules, and in front of their faces, metres. */
const PAD_M = 0.004
const PROUD_M = 0.003
const TAB_H_M = 0.022

export interface StationBox3D {
  id: string
  name: string
  /** World bounds of the station's modules on one rail, metres. */
  x0: number
  x1: number
  y0: number
  y1: number
  /** Their foremost face (the front is −Z). */
  z: number
}

/** About how wide a tab's band is: the label's own width, capped. */
function tabW(name: string, span: number): number {
  return Math.min(Math.max(span, 0.12), name.length * TAB_H_M * 0.62 + 0.01)
}

/** One box per PLC station and rail (#570) round the placed modules - the
 * 3D twin of `stationOutlines` on the 2D plate. */
export function stationBoxes3D(
  placed: readonly PlacedDevice[]
): StationBox3D[] {
  const out = new Map<string, StationBox3D>()
  for (const p of placed) {
    const st = p.device.station
    if (!st) continue
    const [cx, cy, cz] = p.box.center
    const [w, h, d] = p.box.size
    const key = `${st.id}:${p.rail.id}`
    const cur = out.get(key)
    const b = {
      x0: cx - w / 2,
      x1: cx + w / 2,
      y0: cy - h / 2,
      y1: cy + h / 2,
      z: cz - d / 2,
    }
    if (!cur) {
      out.set(key, { id: st.id, name: st.name, ...b })
      continue
    }
    cur.x0 = Math.min(cur.x0, b.x0)
    cur.x1 = Math.max(cur.x1, b.x1)
    cur.y0 = Math.min(cur.y0, b.y0)
    cur.y1 = Math.max(cur.y1, b.y1)
    cur.z = Math.min(cur.z, b.z)
  }
  return [...out.values()]
}

/** Each station's modules outlined in the cabinet, its name on a tab above
 * the outline's left end as seen from the front; the tab opens the
 * station. */
export function StationOutlines3D({
  placed,
}: {
  placed: readonly PlacedDevice[]
}) {
  const nav = useNavigate()
  const boxes = useMemo(() => stationBoxes3D(placed), [placed])
  return boxes.map((b) => {
    const x0 = b.x0 - PAD_M
    const x1 = b.x1 + PAD_M
    const y0 = b.y0 - PAD_M
    const y1 = b.y1 + PAD_M
    const z = b.z - PROUD_M
    return (
      <group key={`${b.id}:${b.x0}:${b.y0}`}>
        <Line
          points={[
            [x0, y0, z],
            [x1, y0, z],
            [x1, y1, z],
            [x0, y1, z],
            [x0, y0, z],
          ]}
          color={STATION_OUTLINE_COLOR}
          lineWidth={1.5}
          dashed
          dashSize={0.01}
          gapSize={0.006}
          raycast={() => null}
        />
        {/* Seen from the front (−Z), the plate's left edge is world +x. */}
        <group
          onClick={(e) => {
            e.stopPropagation()
            void nav({ to: "/stations/$id", params: { id: b.id } })
          }}
          onPointerOver={(e) => {
            e.stopPropagation()
            document.body.style.cursor = "pointer"
          }}
          onPointerOut={() => {
            document.body.style.cursor = ""
          }}
        >
          {/* The label takes no pointer: a clear plate over it does. */}
          <mesh
            position={[
              x1 - tabW(b.name, x1 - x0) / 2,
              y1 + TAB_H_M / 2 + 0.002,
              z - 0.0005,
            ]}
            rotation={[0, Math.PI, 0]}
          >
            <planeGeometry args={[tabW(b.name, x1 - x0), TAB_H_M]} />
            <meshBasicMaterial transparent opacity={0} depthWrite={false} />
          </mesh>
          <FaceLabel
            text={b.name}
            heightM={TAB_H_M}
            maxWidthM={Math.max(x1 - x0, 0.12)}
            anchorX="left"
            color="#ffffff"
            background={STATION_OUTLINE_COLOR}
            position={[x1, y1 + TAB_H_M / 2 + 0.002, z]}
          />
        </group>
      </group>
    )
  })
}
