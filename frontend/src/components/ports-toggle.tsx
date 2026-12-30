import { BarTip, BarToggle } from "@/components/map-toolbar"
import { setPortsOutlined, usePortsOutlined } from "@/lib/ports-outlined"

/** **Ports** on a 3D view's bar: every port outlined, what sits in them
 * see-through. */
export function PortsToggle() {
  const on = usePortsOutlined()
  return (
    <BarTip tip="Outline every port">
      <BarToggle pressed={on} onClick={() => setPortsOutlined(!on)}>
        Ports
      </BarToggle>
    </BarTip>
  )
}
