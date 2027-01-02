import type { Device, ImagePortMarker, ImagePorts } from "@/lib/api"

export const NO_MARKERS: ImagePortMarker[] = []

/** What the interior reads off a device type beyond the device rows: its
 * depth, and the ports marked on its photos. */
export interface TypeFacts {
  depth: number | null
  ports: ImagePorts | null
}

/** The front markers a device's photo carries: its own layout where it has
 * one - which replaces the type's wholesale, as the server reads it -
 * else its type's. */
export function frontMarkers(
  device: Pick<Device, "image_ports">,
  typePorts: ImagePorts | null | undefined
): ImagePortMarker[] {
  const layout =
    device.image_ports != null ? device.image_ports : (typePorts ?? null)
  return layout?.front ?? NO_MARKERS
}
