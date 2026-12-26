import { useQuery } from "@tanstack/react-query"

import type { Device, RackOption } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { unitOptions } from "@/lib/rack-placement"
import { Combobox } from "@/components/ui/combobox"

/** A device's place in a rack: its lowest unit and, half-width, its half. */
export interface UnitSpot {
  position: number
  side: "" | "left" | "right"
}

/** What the device takes up. */
export interface UnitSize {
  height: number
  halfWidth: boolean
  fullDepth: boolean
}

/**
 * Pick a free unit of a rack for a device with no face set. Taken units are
 * listed and disabled, with the device there; a half-width device picks its
 * half along with the unit. `also` holds places given out in the same dialog
 * and not saved yet.
 */
export function RackUnitSelect({
  rack,
  size,
  value,
  onChange,
  exclude,
  also = [],
  label = "Position",
  placeholder = "Not set",
}: {
  rack: RackOption | null
  size: UnitSize
  value: UnitSpot | null
  onChange: (v: UnitSpot | null) => void
  exclude?: string
  also?: (UnitSpot & { name: string; size: UnitSize })[]
  /** Names the control where no Field does. */
  label?: string
  placeholder?: string
}) {
  // The same key as the device form and the elevation.
  const devices = useQuery({
    queryKey: ["rack-devices", rack?.id ?? null],
    queryFn: () => apiAll<Device>(`/api/devices/?rack=${rack!.id}`),
    enabled: !!rack,
  })
  const occupants = [
    ...(devices.data?.results ?? []),
    ...also.map((a) => ({
      id: `new:${a.name}`,
      name: a.name,
      position: a.position,
      face: "" as const,
      rack_width: a.size.halfWidth ? ("half" as const) : ("full" as const),
      rack_side: a.side,
      u_height: a.size.height,
      device_type: { is_full_depth: a.size.fullDepth },
    })),
  ]
  const sides = size.halfWidth ? (["left", "right"] as const) : ([""] as const)
  const options = rack
    ? sides
        .flatMap((side) =>
          unitOptions(
            rack,
            occupants,
            {
              face: "",
              width: size.halfWidth ? "half" : "full",
              side,
              fullDepth: size.fullDepth,
              height: size.height,
            },
            exclude
          ).map((o, i) => ({
            ...o,
            value: `${o.value}:${side}`,
            label: side ? `${o.label} ${side}` : o.label,
            order: i,
          }))
        )
        .sort((a, b) => a.order - b.order)
    : []
  return (
    <Combobox
      aria-label={label}
      value={value ? `${value.position}:${value.side}` : null}
      onChange={(v) => {
        if (!v) return onChange(null)
        const [p, side] = v.split(":")
        onChange({ position: Number(p), side: side as UnitSpot["side"] })
      }}
      options={options}
      noneLabel="Not set"
      placeholder={placeholder}
      searchPlaceholder="Search units…"
      emptyText="No units."
      disabled={!rack}
    />
  )
}
