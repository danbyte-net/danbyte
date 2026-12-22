import { describe, expect, it } from "vitest"

import type { TopologyGraph } from "@/lib/api"
import { kindCount } from "@/lib/neighbors"

import { buildDiagram } from "./diagram/build-diagram"
import { groupBox, groupNote } from "./group-size"
import { DISCOVERED, NO_TOPO_HIDDEN, nodeHidden } from "./hidden"

const neighbor = (id: string, over = {}) => ({
  id,
  label: `n-${id}`,
  platform: "cisco C9200L",
  kind: "switch",
  kind_label: "Switch or router",
  ...over,
})
const one = {
  kind: "unknown_neighbor",
  name: "dist-07",
  count: 1,
  kinds: [{ kind: "switch", count: 1 }],
  neighbors: [neighbor("a")],
}
const many = {
  ...one,
  name: "17 neighbours",
  count: 17,
  kinds: [
    { kind: "phone", count: 14 },
    { kind: "ap", count: 3 },
  ],
}

describe("undocumented neighbours on the map (#581)", () => {
  it("says what one is and counts many by kind", () => {
    expect(groupNote(one)).toBe("cisco C9200L")
    expect(
      groupNote({ ...one, neighbors: [neighbor("a", { platform: "" })] })
    ).toBe("Switch or router")
    expect(groupNote(many)).toBe("14 phones · 3 access points")
    expect(kindCount({ kind: "ap", count: 1 })).toBe("1 access point")
  })

  it("is a card of a site card's size, laid out beside its switch", () => {
    const graph = {
      nodes: [
        {
          id: "dev:1",
          type: "device",
          data: { device_id: "1", name: "core-01", ports: [] },
        },
        { id: "unknown:x", type: "unknown_neighbor", data: one },
      ],
      edges: [
        {
          id: "unknown:1:x",
          source: "dev:1",
          target: "unknown:x",
          type: "ghost",
          data: {
            neighbor: true,
            target_node: "unknown:x",
            pairs: [{ a: "Gi1/0/5", b: "Gi1/0/24" }],
          },
        },
      ],
    } as unknown as TopologyGraph
    const built = buildDiagram(graph, {
      mode: "detailed",
      line: "straight",
      colorMode: "cable",
    })
    const card = built.nodes.find((n) => n.id === "unknown:x")!
    const core = built.nodes.find((n) => n.id === "dev:1")!
    expect(card.type).toBe("unknown_neighbor")
    expect(groupBox(one).rows).toEqual(["dist-07"])
    expect(card.position).not.toEqual(core.position)
    expect(built.edges).toHaveLength(1)
  })

  it("leaves with the LLDP lines, not with a site", () => {
    const n = {
      id: "unknown:x",
      type: "unknown_neighbor",
      data: one,
    } as unknown as TopologyGraph["nodes"][number]
    expect(nodeHidden(n, { ...NO_TOPO_HIDDEN, sites: ["No site"] })).toBe(false)
    expect(nodeHidden(n, { ...NO_TOPO_HIDDEN, kinds: [DISCOVERED] })).toBe(true)
  })
})
