import type { ManagerCable, ManagerCables } from "./manager-edit"

// A manager with three openings at the top and two at the bottom, for tests:
// c1-c3 of one device leave left, c4 right, h1 is hidden, m1 has a route set
// by hand.

const opening = (side: "top" | "bottom", n: number, x_mm: number) => ({
  name: `${side}:${n}`,
  label: `${side === "top" ? "Top" : "Bottom"} ${n}`,
  side,
  x_mm,
  width_mm: 50,
  depth_mm: 40,
  usable_mm2: 800,
})
const out = (way_out: "left" | "right", label: string) => ({
  way_out,
  label,
  width_mm: 50,
  height_mm: 80,
  usable_mm2: 1600,
})
const cable = (
  id: string,
  way: "left" | "right",
  over: Partial<ManagerCable> = {}
): ManagerCable => ({
  id,
  hidden: false,
  label: `CBL-${id}`,
  color: "#0000ff",
  type: "cat6a",
  diameter_mm: 6,
  from: "sw1",
  to: "pp1",
  ends: [
    {
      end: "A",
      side: "top",
      opening: null,
      auto_opening: "top:1",
      port: `Gi${id}`,
      device: "sw1",
      x_mm: -150,
      through: true,
      behind: false,
    },
  ],
  way_out: way,
  way_out_by_hand: false,
  auto_way_out: way,
  route_by_hand: false,
  group: 1,
  ...over,
})

export const manager = (over: Partial<ManagerCables> = {}): ManagerCables => ({
  id: "row",
  key: "manual:row",
  label: "CM-1 U20",
  u_height: 1,
  rack: { id: "r1", name: "R1" },
  version: "v1",
  fill_limit_pct: 40,
  openings: [
    opening("top", 1, -150),
    opening("top", 2, 0),
    opening("top", 3, 150),
    opening("bottom", 1, -150),
    opening("bottom", 2, 150),
  ],
  ways_out: [out("left", "Left"), out("right", "Right")],
  cables: [
    cable("c1", "left"),
    cable("c2", "left"),
    cable("c3", "left"),
    cable("c4", "right", { group: 2 }),
    cable("hidden-1", "left", { hidden: true, label: "" }),
    cable("m1", "right", { route_by_hand: true, group: 2 }),
  ],
  bundles: [],
  ...over,
})
