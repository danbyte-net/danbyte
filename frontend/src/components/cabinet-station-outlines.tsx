import { useNavigate } from "@tanstack/react-router"

import type { DinRail, Device } from "@/lib/api"
import { deviceBody } from "@/lib/din-geometry"
import { usePlatePx } from "@/components/cabinet-elevation"

/** Around a station's modules, mm in screen pixels. */
const PAD_PX = 3
const TAB_PX = 14
const TAB_FONT_PX = 10

export interface StationOutline {
  id: string
  name: string
  x: number
  y: number
  width: number
  height: number
}

/**
 * The box round each PLC station's modules on one rail (#570): one box per
 * station and rail, so a station split across rails gets one on each.
 */
export function stationOutlines(
  rails: Pick<DinRail, "id" | "x_mm" | "y_mm">[],
  devices: Device[]
): StationOutline[] {
  const railById = new Map(rails.map((r) => [r.id, r]))
  const boxes = new Map<string, StationOutline>()
  for (const d of devices) {
    if (!d.station || !d.din_rail) continue
    const rail = railById.get(d.din_rail.id)
    if (!rail) continue
    const body = deviceBody(rail, d.din_offset_mm, d.device_type)
    if (!body) continue
    const key = `${d.station.id}:${rail.id}`
    const cur = boxes.get(key)
    if (!cur) {
      boxes.set(key, { id: d.station.id, name: d.station.name, ...body })
      continue
    }
    const x2 = Math.max(cur.x + cur.width, body.x + body.width)
    const y2 = Math.max(cur.y + cur.height, body.y + body.height)
    cur.x = Math.min(cur.x, body.x)
    cur.y = Math.min(cur.y, body.y)
    cur.width = x2 - cur.x
    cur.height = y2 - cur.y
  }
  return [...boxes.values()]
}

/** Each station's modules outlined on the plate, its name on a tab above
 * that opens the station. Drawn inside a `CabinetElevation`, over the
 * bodies. */
export function CabinetStationOutlines({
  rails,
  devices,
}: {
  rails: Pick<DinRail, "id" | "x_mm" | "y_mm">[]
  devices: Device[]
}) {
  const px = usePlatePx()
  const nav = useNavigate()
  const boxes = stationOutlines(rails, devices)
  if (boxes.length === 0) return null
  const pad = px(PAD_PX)
  const tabH = px(TAB_PX)
  return (
    <g data-part="station-outlines">
      {boxes.map((b) => {
        const x = b.x - pad
        const y = b.y - pad
        const open = () => nav({ to: "/stations/$id", params: { id: b.id } })
        const tabW = px(b.name.length * TAB_FONT_PX * 0.62 + 10)
        return (
          <g key={`${b.id}:${b.x}:${b.y}`}>
            <rect
              x={x}
              y={y}
              width={b.width + 2 * pad}
              height={b.height + 2 * pad}
              rx={px(3)}
              className="pointer-events-none fill-none stroke-primary"
              strokeWidth={1.5}
              strokeDasharray="5 3"
              vectorEffect="non-scaling-stroke"
            />
            <g
              role="link"
              tabIndex={0}
              aria-label={`Station ${b.name}`}
              className="cursor-pointer outline-none [&:focus-visible>rect]:stroke-foreground"
              onClick={open}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault()
                  open()
                }
              }}
            >
              <rect
                x={x}
                y={y - tabH}
                width={tabW}
                height={tabH}
                rx={px(2)}
                className="fill-primary stroke-primary hover:fill-primary/85"
                vectorEffect="non-scaling-stroke"
              />
              <text
                x={x + px(5)}
                y={y - tabH / 2}
                dominantBaseline="central"
                fontSize={px(TAB_FONT_PX)}
                className="pointer-events-none fill-primary-foreground font-medium"
              >
                {b.name}
              </text>
            </g>
          </g>
        )
      })}
    </g>
  )
}
