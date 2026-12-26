// @vitest-environment jsdom
import L from "leaflet"
import { describe, expect, it } from "vitest"

import type { CableRoute, SiteMapConnection } from "@/lib/api"

import { buildDrawnCablesLayer, type DrawnCable } from "./cable-geo-route"
import { buildConnectionsLayer } from "./connections-layer"
import { buildRoutesLayer } from "./routes-layer"

// Leaflet writes a tooltip as HTML, and names are text anyone may have typed.

const NAME = `<img src=x onerror="alert(1)">`

function tips(group: L.LayerGroup): string[] {
  return group
    .getLayers()
    .map((l) => l.getTooltip()?.getContent())
    .filter((c): c is string => typeof c === "string")
}

function expectEscaped(group: L.LayerGroup) {
  const found = tips(group)
  expect(found).toHaveLength(1)
  expect(found[0]).toContain("&lt;img")
  expect(found[0]).not.toContain("<img")
}

const route: CableRoute = {
  id: "r",
  numid: 1,
  name: NAME,
  kind: "duct",
  color: "",
  waypoints: [
    [55, 10],
    [56, 11],
  ],
  description: "",
  cables: [],
  created_at: "",
  updated_at: "",
}

const edge: SiteMapConnection = {
  id: "c",
  kind: "circuit",
  name: NAME,
  site_a: { id: "a", name: NAME, latitude: 55, longitude: 10 },
  site_z: { id: "z", name: NAME, latitude: 56, longitude: 11 },
  color: "",
  status: null,
  meta: {},
}

const cable: DrawnCable = {
  id: "k",
  label: NAME,
  color: "",
  path: [
    [55, 10],
    [56, 11],
  ],
  routed: false,
  ends: [NAME, NAME],
}

describe("map line tooltips", () => {
  it("escapes a cable route's name", () => {
    expectEscaped(
      buildRoutesLayer([route], { selectedId: null, onSelect: () => {} })
    )
  })

  it.each(["type", "utilization"] as const)(
    "escapes connection and cable names, coloured by %s",
    (colorBy) => {
      expectEscaped(buildConnectionsLayer([edge], () => {}, colorBy).group)
      expectEscaped(
        buildDrawnCablesLayer([cable], { highlightIds: new Set(), colorBy })
      )
    }
  )
})
