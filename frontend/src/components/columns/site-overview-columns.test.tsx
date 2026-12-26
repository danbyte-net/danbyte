import { describe, expect, it } from "vitest"

import type { RiskReason, SiteOverviewRow } from "@/lib/api"
import {
  arrivingLink,
  overviewLink,
  reasonLink,
  reasonText,
} from "@/lib/site-overview"
import { buildSiteOverviewColumns } from "./site-overview-columns"

const DATA = { installed_rack_statuses: ["active", "reserved"] }

function row(patch: Partial<SiteOverviewRow> = {}): SiteOverviewRow {
  return {
    id: "s1",
    name: "Aarhus",
    region: null,
    risk: { level: "low", reasons: [] },
    cves: 0,
    fix_first: 0,
    devices: 4,
    devices_planned: 0,
    racks: 2,
    racks_planned: 0,
    capacity: { used: 10, total: 84, pct: 11.9 },
    arriving: {
      devices: 0,
      parts: 0,
      late_devices: 0,
      late_parts: 0,
      first_expected_on: null,
    },
    stock: 1,
    stock_planned: 0,
    alerts: 0,
    ending: 0,
    tasks: 0,
    coverage: { known: 3, total: 4 },
    linked: ["devices", "racks", "capacity", "stock"],
    ...patch,
  }
}

describe("overview links", () => {
  it("go to the site's list", () => {
    expect(overviewLink(row(), "devices", DATA)).toEqual({
      to: "/devices",
      search: { site: "s1" },
    })
    expect(overviewLink(row(), "racks", DATA)?.search).toEqual({ site: "s1" })
    expect(overviewLink(row(), "capacity", DATA)).toEqual({
      to: "/sites/$id",
      params: { id: "s1" },
      search: { tab: "capacity" },
    })
  })

  it("leave planned equipment out where the site has some", () => {
    const r = row({ devices_planned: 1, racks_planned: 1, stock_planned: 2 })
    expect(overviewLink(r, "devices", DATA)?.search).toEqual({
      site: "s1",
      expected_on: "__none__",
    })
    expect(overviewLink(r, "racks", DATA)?.search).toEqual({
      site: "s1",
      status: "active,reserved",
    })
    expect(overviewLink(r, "stock", DATA)?.search).toEqual({
      view: "stock",
      site: "s1",
      expected_on: "__none__",
    })
  })

  it("are withheld where the list shows another number", () => {
    expect(overviewLink(row({ linked: [] }), "devices", DATA)).toBeNull()
  })

  it("open what is arriving, or only the late ones", () => {
    expect(arrivingLink(row(), "devices").search.expected_on).toBe("due,late")
    expect(arrivingLink(row(), "parts", true)).toEqual({
      to: "/inventory",
      search: { site: "s1", expected_on: "late" },
    })
  })
})

describe("risk reasons", () => {
  const reason = (patch: Partial<RiskReason>): RiskReason => ({
    code: "fix_first",
    level: "high",
    count: 1,
    linked: true,
    ...patch,
  })

  it("read as short facts", () => {
    expect(reasonText(reason({}))).toBe("1 Fix first CVE")
    expect(reasonText(reason({ count: 3 }))).toBe("3 Fix first CVEs")
    expect(reasonText(reason({ code: "capacity", count: 97.5 }))).toBe(
      "Rack space 97.5% used"
    )
    expect(
      reasonText(reason({ code: "vulnerabilities_off", count: null }))
    ).toBe("Vulnerability checking is off")
  })

  it("link to their list when it shows the same", () => {
    const r = row({ linked: ["fix_first", "violations"] })
    expect(reasonLink(r, reason({}), DATA)?.search).toEqual({
      site: "s1",
      priority: "fix_first",
    })
    expect(
      reasonLink(r, reason({ code: "violations" }), DATA)?.search
    ).toMatchObject({ tab: "violations", severity: "critical", site: "s1" })
    expect(reasonLink(r, reason({ linked: false }), DATA)).toBeNull()
    expect(
      reasonLink(
        row({ devices_planned: 1 }),
        reason({ code: "few_versions", level: "no_data", count: 3 }),
        DATA
      )?.search
    ).toEqual({
      site: "s1",
      software_version: "__none__",
      expected_on: "__none__",
    })
  })
})

describe("overview columns", () => {
  const columns = buildSiteOverviewColumns(DATA)
  const value = (id: string, r: SiteOverviewRow) => {
    const c = columns.find((x) => x.id === id) as unknown as {
      accessorFn: (r: SiteOverviewRow) => unknown
    }
    return c.accessorFn(r)
  }

  it("hold the site's numbers in order", () => {
    expect(columns.map((c) => c.id)).toEqual([
      "name",
      "region",
      "risk",
      "cves",
      "devices",
      "racks",
      "capacity",
      "arriving",
      "address_space",
      "stock",
      "alerts",
      "ending",
      "tasks",
      "coverage",
    ])
  })

  it("sort a number the reader may not view last, never as 0", () => {
    const hidden = row({
      devices: null,
      arriving: {
        devices: null,
        parts: null,
        late_devices: 0,
        late_parts: 0,
        first_expected_on: null,
      },
    })
    expect(value("devices", hidden)).toBeUndefined()
    expect(value("arriving", hidden)).toBeUndefined()
    expect(value("devices", row({ devices: 0 }))).toBe(0)
  })

  it("rank the risk worst highest", () => {
    const at = (level: SiteOverviewRow["risk"]["level"]) =>
      value("risk", row({ risk: { level, reasons: [] } })) as number
    expect(at("high")).toBeGreaterThan(at("medium"))
    expect(at("low")).toBeGreaterThan(at("no_data"))
  })
})

describe("the CVEs column", () => {
  const cves = buildSiteOverviewColumns(DATA).find((c) => c.id === "cves")!
  const value = (r: SiteOverviewRow) =>
    (
      cves as { accessorFn: (r: SiteOverviewRow, i: number) => unknown }
    ).accessorFn(r, 0)

  it("has no number when no version is known and none was found", () => {
    expect(value(row({ coverage: { known: 0, total: 4 } }))).toBeUndefined()
  })

  it("keeps a real 0, and what was found on a virtual machine", () => {
    expect(value(row())).toBe(0)
    expect(value(row({ cves: 2, coverage: { known: 0, total: 4 } }))).toBe(2)
  })
})

describe("the Address space column", () => {
  const col = buildSiteOverviewColumns(DATA).find(
    (c) => c.id === "address_space"
  )!
  const facet = col.meta!.facet as {
    get: (r: SiteOverviewRow) => string | null
  }
  const space = {
    first: "10.20.0.0/18",
    blocks: 2,
    family: 4 as const,
    used_pct: 100,
    roles: [{ id: "r1", name: "IT", color: "#2563eb", size: "/19" }],
    unlabelled: true,
  }

  it("files a site under no, unlabelled or labelled space", () => {
    expect(facet.get(row({ address_space: null }))).toBeNull()
    expect(
      facet.get(row({ address_space: { ...space, blocks: 0, first: null } }))
    ).toBe("none")
    expect(facet.get(row({ address_space: space }))).toBe("unlabelled")
    expect(
      facet.get(row({ address_space: { ...space, unlabelled: false } }))
    ).toBe("labelled")
  })

  it("exports the blocks and the role split", () => {
    const exp = col.meta!.export!.value as (r: SiteOverviewRow) => string
    expect(exp(row({ address_space: space }))).toBe("10.20.0.0/18 +1 IT /19")
  })
})
