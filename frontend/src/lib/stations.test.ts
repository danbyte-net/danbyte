import { describe, expect, it } from "vitest"

import type { Device, StationLayout, StationMember } from "@/lib/api"
import {
  DEFAULT_MODULE_MM,
  RAIL_OVERHANG_MM,
  MISSING_SLOT_MM,
  captionsFit,
  moduleName,
  moveInOrder,
  nextSlot,
  stationCabinet,
  stationNotices,
  stationPlate,
  stationStrip,
  stripDevices,
} from "@/lib/stations"

function member(
  id: string,
  slot: number,
  extra: Partial<StationMember> = {}
): StationMember {
  return {
    id,
    name: id,
    slot,
    is_controller: false,
    device_type: {
      id: `t-${id}`,
      name: "Module",
      part_number: "",
      width_mm: 25,
      io: null,
      io_summary: "",
    },
    role: null,
    status: null,
    serial_number: "",
    software_version: "",
    cabinet: null,
    din_rail: null,
    din_offset_mm: null,
    ...extra,
  }
}

const layout = (over: Partial<StationLayout> = {}): StationLayout => ({
  placed: 0,
  rails: 0,
  cabinets: 0,
  loose: 0,
  order: true,
  rail: null,
  ...over,
})

describe("stationStrip", () => {
  it("packs unplaced members in slot order, a missing slot as a gap", () => {
    const strip = stationStrip(
      [member("c", 3), member("a", 1), member("b", 2)],
      new Map(),
      layout()
    )
    expect(strip.fromRail).toBe(false)
    expect(strip.slots.map((s) => [s.member.id, s.x])).toEqual([
      ["a", 0],
      ["b", 25],
      ["c", 50],
    ])
    const gap = stationStrip(
      [member("a", 1), member("c", 4)],
      new Map(),
      layout()
    )
    expect(gap.slots[1].x).toBe(25 + MISSING_SLOT_MM)
    expect(gap.add.x).toBe(25 + MISSING_SLOT_MM + 25)
    expect(gap.length).toBe(gap.add.x + DEFAULT_MODULE_MM)
  })

  it("keeps the rail's real offsets when all are on one rail in order", () => {
    const rail = { id: "r", label: "A" }
    const strip = stationStrip(
      [
        member("a", 1, { din_rail: rail, din_offset_mm: 100 }),
        member("b", 2, { din_rail: rail, din_offset_mm: 140 }),
      ],
      new Map(),
      layout({ placed: 2, rails: 1, cabinets: 1 })
    )
    expect(strip.fromRail).toBe(true)
    expect(strip.slots.map((s) => s.x)).toEqual([0, 40])
    expect(strip.add.x).toBe(65)
  })

  it("falls back to packing when the rail order differs", () => {
    const rail = { id: "r", label: "A" }
    const strip = stationStrip(
      [
        member("a", 1, { din_rail: rail, din_offset_mm: 140 }),
        member("b", 2, { din_rail: rail, din_offset_mm: 100 }),
      ],
      new Map(),
      layout({ placed: 2, rails: 1, cabinets: 1, order: false })
    )
    expect(strip.fromRail).toBe(false)
    expect(strip.slots.map((s) => s.x)).toEqual([0, 25])
  })

  it("puts loaded devices on the virtual rail at their strip offsets", () => {
    const dev = {
      id: "a",
      name: "a",
      device_type: {
        id: "t",
        width_mm: 25,
        height_mm: 100,
        din_rail_mm: null,
        din_profiles: [],
      },
    } as unknown as Device
    const strip = stationStrip(
      [member("a", 1)],
      new Map([["a", dev]]),
      layout()
    )
    const [drawn] = stripDevices(strip)
    expect(drawn.din_rail?.id).toBe(strip.rail.id)
    expect(drawn.din_offset_mm).toBe(0)
    expect(drawn.device_type?.din_rail_mm).toBe(50)
  })
})

describe("stationNotices", () => {
  it("says nothing for an unplaced station", () => {
    expect(stationNotices(layout())).toEqual([])
    expect(stationNotices(null)).toEqual([])
  })
  it("names a split, loose modules and a differing order", () => {
    expect(
      stationNotices(layout({ placed: 3, rails: 2, cabinets: 1, loose: 1 }))
    ).toEqual([
      { kind: "split", text: "Split across 2 rails" },
      { kind: "loose", text: "1 not on the rail" },
    ])
    expect(
      stationNotices(layout({ placed: 2, rails: 1, cabinets: 1, order: false }))
    ).toEqual([{ kind: "order", text: "Rail order differs" }])
  })
})

describe("slots and names", () => {
  it("offers the slot after the last, else the first", () => {
    expect(nextSlot({ first_slot: 1, members: [] })).toBe(1)
    expect(
      nextSlot({ first_slot: 0, members: [member("a", 1), member("b", 4)] })
    ).toBe(5)
  })
  it("names a module after its station and slot, skipping taken names", () => {
    expect(moduleName({ name: "L2", members: [] }, 3)).toBe("L2-S3")
    expect(moduleName({ name: "L2", members: [member("L2-S3", 1)] }, 3)).toBe(
      "L2-S4"
    )
  })
  it("moves an id to a new index", () => {
    expect(moveInOrder(["a", "b", "c"], "a", 2)).toEqual(["b", "c", "a"])
    expect(moveInOrder(["a", "b", "c"], "c", 0)).toEqual(["c", "a", "b"])
    expect(moveInOrder(["a", "b", "c"], "b", 9)).toEqual(["a", "c", "b"])
  })
})

const device = (id: string, type: Record<string, unknown> | null) =>
  ({ id, name: id, device_type: type }) as unknown as Device
const s7 = (over: Record<string, unknown> = {}) => ({
  id: "t",
  width_mm: 35,
  height_mm: 147,
  din_rail_mm: null,
  din_profiles: ["ts35", "s7-1500"],
  ...over,
})

describe("stationPlate", () => {
  const plateOf = (
    types: (Record<string, unknown> | null)[],
    slots: number[]
  ) =>
    stationPlate(
      stationStrip(
        slots.map((slot, i) => member(`m${i}`, slot)),
        new Map(types.map((t, i) => [`m${i}`, device(`m${i}`, t)])),
        layout()
      )
    )

  it("puts the modules side by side on a rail that runs past them", () => {
    const plate = plateOf([s7(), s7({ width_mm: 25 })], [1, 2])
    expect(plate.devices.map((d) => d.din_offset_mm)).toEqual([
      RAIL_OVERHANG_MM,
      RAIL_OVERHANG_MM + 35,
    ])
    expect(plate.width).toBe(60 + 2 * RAIL_OVERHANG_MM)
    expect(plate.rail.length_mm).toBe(plate.width)
  })

  it("leaves an empty slot as a gap", () => {
    const [a, b] = plateOf([s7(), s7()], [1, 3]).devices
    expect(b.din_offset_mm! - a.din_offset_mm!).toBe(35 + MISSING_SLOT_MM)
  })

  it("takes the PLC's own rail where every type mounts on it", () => {
    const plate = plateOf([s7(), s7()], [1, 2])
    expect(plate.rail.profile).toBe("s7-1500")
    expect(plate.height).toBe(155)
    const mixed = plateOf([s7(), s7({ din_profiles: ["ts35"] })], [1, 2])
    expect(mixed.rail.profile).toBe("ts35")
    expect(mixed.height).toBe(147)
  })

  it("reaches as far over the rail as any module does", () => {
    const plate = plateOf(
      [s7({ din_rail_mm: 40, din_profiles: ["ts35"] }), s7()],
      [1, 2]
    )
    expect(plate.rail.y_mm).toBe(73.5)
    expect(plate.height).toBe(73.5 + 107)
  })

  it("draws a module without a type as a plain body", () => {
    const [d] = plateOf([null], [1]).devices
    expect(d.device_type).toMatchObject({
      id: "",
      width_mm: 25,
      height_mm: 120,
    })
  })
})

describe("stationCabinet", () => {
  const on = (cabinet: string | null) =>
    cabinet
      ? {
          cabinet: { id: cabinet, name: cabinet },
          din_rail: { id: "r", label: "A" },
        }
      : {}
  const of = (cabinets: (string | null)[]) =>
    stationCabinet({
      members: cabinets.map((c, i) => member(`m${i}`, i, on(c))),
      layout: layout({ cabinets: new Set(cabinets.filter(Boolean)).size }),
    })

  it("is the one cabinet every module hangs in", () => {
    expect(of(["k1", "k1"])).toBe("k1")
    expect(of(["k1", "k2"])).toBeNull()
    expect(of(["k1", null])).toBeNull()
    expect(of([null])).toBeNull()
    expect(of([])).toBeNull()
  })
})

describe("captionsFit", () => {
  it("is all or none", () => {
    expect(captionsFit([50, 60], [80, 70])).toBe(true)
    expect(captionsFit([50, 66], [80, 70])).toBe(false)
    expect(captionsFit([], [])).toBe(true)
  })
})
