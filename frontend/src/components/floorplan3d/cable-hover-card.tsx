import { Html } from "@react-three/drei"

import { KeepInView } from "./keep-in-view"
import type { Vec3 } from "./way-geometry"

/** The cable under the pointer: its label, its ports and, for a route not
 * accepted yet, that it is a proposal. */
export function CableHoverCard({
  at,
  label,
  ports,
  proposed = false,
}: {
  at: Vec3
  label: string
  ports: readonly string[]
  proposed?: boolean
}) {
  return (
    <Html position={at} zIndexRange={[20, 0]} style={{ pointerEvents: "none" }}>
      <KeepInView>
        <div className="ml-3 -translate-y-1/2 rounded-md border border-border bg-popover/95 px-2 py-1.5 text-[11px] whitespace-nowrap text-popover-foreground shadow-md">
          <div className="font-semibold">{label || "Cable"}</div>
          <div className="font-mono text-muted-foreground">
            {ports.join(" · ")}
          </div>
          {proposed && (
            <div className="text-muted-foreground">Proposed route</div>
          )}
        </div>
      </KeepInView>
    </Html>
  )
}
