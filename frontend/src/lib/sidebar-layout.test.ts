import { describe, expect, it } from "vitest"

import {
  mergeOrder,
  listSidebar,
  moveToBottom,
  moveToMain,
  orderSections,
  parseLayout,
  placeSidebar,
  setBottomOrder,
  setHidden,
  setItemOrder,
  setSectionOrder,
  type SidebarLayout,
} from "./sidebar-layout"

type Item = { id: string; bottom?: boolean }
type Section = {
  id: string
  bottom?: boolean
  clusters: { label?: string; items: Item[] }[]
}

const sec = (id: string, ...clusters: string[][]): Section => ({
  id,
  clusters: clusters.map((ids, i) => ({
    label: clusters.length > 1 ? `c${i}` : undefined,
    items: ids.map((x) => ({ id: x })),
  })),
})

const MENU: Section[] = [
  sec("org", ["/tenants", "/sites"]),
  sec("ipam", ["/prefixes", "/ips", "/ip-ranges"], ["/vlans", "/vlan-groups"]),
  sec("dcim", ["/devices", "/racks"]),
  sec("power", ["/power-feeds", "/power-panels"]),
]

const layout = (p: Partial<SidebarLayout>): SidebarLayout => ({
  v: 1,
  order: [],
  hidden: [],
  items: {},
  ...p,
})

const ids = (sections: Section[]) => sections.map((s) => s.id)
const entries = (s: Section | undefined) =>
  (s?.clusters ?? []).map((c) => c.items.map((i) => i.id))

const menuOf = (menu: Section[], l: SidebarLayout | null) =>
  placeSidebar(menu, l).main

describe("the Rules entry, new beside Compliance", () => {
  const audit = (...ids: string[]) => [
    sec("governance", ["/certificates"], ids),
  ]
  const saved = layout({
    items: { governance: ["/jobs", "/audit-log", "/compliance"] },
  })

  it("comes after Compliance in a menu somebody ordered before", () => {
    const menu = audit("/compliance", "/rules", "/audit-log", "/jobs")
    expect(entries(menuOf(menu, saved)[0])[1]).toEqual([
      "/jobs",
      "/audit-log",
      "/compliance",
      "/rules",
    ])
    // Compliance hidden: the rules are a page of their own.
    expect(
      entries(menuOf(menu, setHidden(saved, "/compliance", true))[0])[1]
    ).toEqual(["/jobs", "/audit-log", "/rules"])
  })

  it("is there for somebody who doesn't see Compliance", () => {
    expect(entries(menuOf(audit("/rules", "/audit-log"), saved)[0])[1]).toEqual(
      ["/rules", "/audit-log"]
    )
  })
})

describe("parseLayout", () => {
  it("keeps what was set for a page that moved", () => {
    const old = parseLayout({
      v: 1,
      hidden: ["/monitoring/problems"],
      items: { monitoring: ["/alerts", "/monitoring/problems"] },
      bottom: ["/monitoring/on-call", "/on-call"],
    })
    expect(old?.hidden).toEqual(["/problems"])
    expect(old?.bottom).toEqual(["/on-call"])
  })

  it("reads a stored layout", () => {
    expect(
      parseLayout({ v: 1, order: ["a"], hidden: ["b"], items: { a: ["/x"] } })
    ).toEqual(layout({ order: ["a"], hidden: ["b"], items: { a: ["/x"] } }))
  })

  it("treats nothing, or an unknown version, as no layout", () => {
    expect(parseLayout(null)).toBeNull()
    expect(parseLayout(undefined)).toBeNull()
    expect(parseLayout("x")).toBeNull()
    expect(parseLayout({ v: 2, hidden: ["ipam"] })).toBeNull()
  })

  it("drops values that are not ids", () => {
    expect(
      parseLayout({ v: 1, order: "ipam", hidden: ["ipam", 3], items: [] })
    ).toEqual(layout({ hidden: ["ipam"] }))
  })
})

describe("mergeOrder", () => {
  it("applies the saved order", () => {
    expect(mergeOrder(["a", "b", "c"], ["c", "a", "b"])).toEqual([
      "c",
      "a",
      "b",
    ])
  })

  it("keeps a new id after the shipped id before it", () => {
    // "n" shipped between a and b after the order was saved.
    expect(mergeOrder(["a", "n", "b", "c"], ["c", "b", "a"])).toEqual([
      "c",
      "b",
      "a",
      "n",
    ])
  })

  it("puts a new first id first", () => {
    expect(mergeOrder(["n", "a", "b"], ["b", "a"])).toEqual(["n", "b", "a"])
  })

  it("drops saved ids that no longer ship, and duplicates", () => {
    expect(mergeOrder(["a", "b"], ["gone", "b", "b", "a"])).toEqual(["b", "a"])
  })

  it("is the shipped order when nothing is saved", () => {
    expect(mergeOrder(["a", "b", "c"], [])).toEqual(["a", "b", "c"])
  })
})

describe("the menu a layout gives", () => {
  it("is the shipped menu with no layout", () => {
    expect(menuOf(MENU, null)).toEqual(MENU)
  })

  it("hides whole sections", () => {
    const out = menuOf(MENU, layout({ hidden: ["power", "org"] }))
    expect(ids(out)).toEqual(["ipam", "dcim"])
  })

  it("hides single entries, dropping a cluster left empty", () => {
    const out = menuOf(
      MENU,
      layout({ hidden: ["/ips", "/vlans", "/vlan-groups"] })
    )
    expect(entries(out.find((s) => s.id === "ipam"))).toEqual([
      ["/prefixes", "/ip-ranges"],
    ])
  })

  it("drops a section whose entries are all hidden", () => {
    const out = menuOf(
      MENU,
      layout({ hidden: ["/power-feeds", "/power-panels"] })
    )
    expect(ids(out)).not.toContain("power")
  })

  it("orders sections", () => {
    const out = menuOf(
      MENU,
      layout({ order: ["power", "dcim", "ipam", "org"] })
    )
    expect(ids(out)).toEqual(["power", "dcim", "ipam", "org"])
  })

  it("orders entries within their cluster", () => {
    const out = menuOf(
      MENU,
      layout({
        items: {
          ipam: ["/ip-ranges", "/prefixes", "/ips", "/vlan-groups", "/vlans"],
        },
      })
    )
    expect(entries(out.find((s) => s.id === "ipam"))).toEqual([
      ["/ip-ranges", "/prefixes", "/ips"],
      ["/vlan-groups", "/vlans"],
    ])
  })

  it("shows sections and entries added after the layout was saved", () => {
    const saved = layout({
      order: ["dcim", "org", "ipam", "power"],
      hidden: ["power", "/racks"],
      items: { dcim: ["/racks", "/devices"] },
    })
    const next: Section[] = [
      ...MENU.slice(0, 2),
      sec("dcim", ["/devices", "/cables", "/racks"]),
      sec("wireless", ["/wireless-lans"]),
      MENU[3],
    ]
    const out = menuOf(next, saved)
    // Wireless ships right after DCIM, so it lands after DCIM in the
    // user's order - shown, though Power beside it stays hidden.
    expect(ids(out)).toEqual(["dcim", "wireless", "org", "ipam"])
    expect(entries(out[0])).toEqual([["/devices", "/cables"]])
  })

  it("ignores ids of sections and entries that are gone", () => {
    const out = menuOf(
      MENU,
      layout({ order: ["vpn", "dcim"], hidden: ["vpn", "/old"] })
    )
    expect(ids(out)).toEqual(["org", "ipam", "dcim", "power"])
  })
})

describe("orderSections", () => {
  it("keeps hidden sections, for the editor to list", () => {
    const out = orderSections(
      MENU,
      layout({ order: ["power", "org", "ipam", "dcim"], hidden: ["power"] })
    )
    expect(ids(out)).toEqual(["power", "org", "ipam", "dcim"])
  })
})

describe("layout edits", () => {
  it("hides and shows an id", () => {
    const hidden = setHidden(null, "ipam", true)
    expect(hidden.hidden).toEqual(["ipam"])
    expect(setHidden(hidden, "ipam", true).hidden).toEqual(["ipam"])
    expect(setHidden(hidden, "ipam", false).hidden).toEqual([])
  })

  it("keeps hidden ids of entries not on the current menu", () => {
    const out = setHidden(layout({ hidden: ["/jobs"] }), "power", true)
    expect(out.hidden).toEqual(["/jobs", "power"])
  })

  it("stores section and entry order", () => {
    const a = setSectionOrder(null, ["dcim", "ipam"])
    const b = setItemOrder(a, "dcim", ["/racks", "/devices"])
    expect(b).toEqual(
      layout({
        order: ["dcim", "ipam"],
        items: { dcim: ["/racks", "/devices"] },
      })
    )
  })
})

describe("the bottom of the menu (#589)", () => {
  const FULL: Section[] = [
    ...MENU,
    { ...sec("governance", ["/compliance", "/jobs"]), bottom: true },
    { ...sec("admin", ["/users"]), bottom: true },
  ]
  const at = (l: SidebarLayout | null, menu = FULL) => {
    const p = placeSidebar(menu, l)
    return { main: ids(p.main), bottom: p.bottom.map((r) => r.id) }
  }
  const DEFAULT = ["governance", "admin"]

  it("holds what ships there, with no layout", () => {
    expect(at(null)).toEqual({
      main: ["org", "ipam", "dcim", "power"],
      bottom: DEFAULT,
    })
  })

  it("gives a layout saved before it the same, losing nothing", () => {
    const old = parseLayout({
      v: 1,
      order: ["admin", "dcim", "ipam", "governance", "org", "power"],
      hidden: ["governance", "/racks"],
      items: { ipam: ["/ips", "/prefixes"] },
    })
    const p = placeSidebar(FULL, old)
    expect(ids(p.main)).toEqual(["dcim", "ipam", "org", "power"])
    // Hidden stays hidden, and the old order still holds down there.
    expect(p.bottom.map((r) => r.id)).toEqual(["admin"])
    expect(entries(p.main[0])).toEqual([["/devices"]])
    expect(entries(p.main[1])[0]).toEqual(["/ips", "/ip-ranges", "/prefixes"])
    expect(at({ ...old!, hidden: [] }).bottom).toEqual(["admin", "governance"])
  })

  it("moves a single page out of its section, and back", () => {
    const down = moveToBottom(null, DEFAULT, "/ips", "admin")
    const p = placeSidebar(FULL, down)
    expect(p.bottom.map((r) => [r.kind, r.id])).toEqual([
      ["section", "governance"],
      ["page", "/ips"],
      ["section", "admin"],
    ])
    expect(entries(p.main.find((s) => s.id === "ipam"))[0]).toEqual([
      "/prefixes",
      "/ip-ranges",
    ])
    const up = moveToMain(down, ["governance", "/ips", "admin"], "/ips")
    expect(at(up).bottom).toEqual(DEFAULT)
    expect(
      entries(placeSidebar(FULL, up).main.find((s) => s.id === "ipam"))[0]
    ).toEqual(["/prefixes", "/ips", "/ip-ranges"])
  })

  it("moves a section up for good, and down again", () => {
    const up = moveToMain(null, DEFAULT, "governance")
    expect(at(up)).toEqual({
      main: ["org", "ipam", "dcim", "power", "governance"],
      bottom: ["admin"],
    })
    expect(at(moveToBottom(up, ["admin"], "governance"))).toEqual({
      main: ["org", "ipam", "dcim", "power"],
      bottom: ["admin", "governance"],
    })
  })

  it("is not there in the standard menu, whatever was put in it", () => {
    const l = moveToBottom(
      layout({ hidden: ["power", "/jobs"] }),
      DEFAULT,
      "/ips"
    )
    const list = listSidebar(FULL, l)
    expect(ids(list)).toEqual(["org", "ipam", "dcim", "governance", "admin"])
    expect(entries(list[1])[0]).toEqual(["/prefixes", "/ips", "/ip-ranges"])
    expect(entries(list[3])).toEqual([["/compliance"]])
  })

  it("keeps the order dragged there", () => {
    expect(at(setBottomOrder(null, ["admin", "governance"])).bottom).toEqual([
      "admin",
      "governance",
    ])
  })

  it("answers to a page's own switch once it has its own row", () => {
    const l = moveToBottom(layout({ hidden: ["ipam"] }), DEFAULT, "/ips")
    expect(at(l).bottom).toEqual([...DEFAULT, "/ips"])
    expect(at(setHidden(l, "/ips", true)).bottom).toEqual(DEFAULT)
  })

  it("places a plugin where it asks, unless the user moved it", () => {
    const plugin: Section[] = [
      ...FULL,
      { ...sec("plugin:Acme", ["/p/acme"]), bottom: true },
    ]
    // Installed after the layout was saved.
    const saved = setBottomOrder(null, ["admin", "governance"])
    expect(at(saved, plugin).bottom).toEqual([
      "admin",
      "plugin:Acme",
      "governance",
    ])
    const up = moveToMain(
      saved,
      ["admin", "plugin:Acme", "governance"],
      "plugin:Acme"
    )
    expect(at(up, plugin).main).toContain("plugin:Acme")
  })

  it("keeps ids this menu does not have", () => {
    // Another tenant's plugin page, kept there from that tenant.
    const l = layout({ bottom: ["governance", "/p/other", "admin"] })
    const next = moveToBottom(l, DEFAULT, "power")
    expect(next.bottom).toEqual(["governance", "admin", "power", "/p/other"])
    expect(at(next).bottom).toEqual(["governance", "admin", "power"])
  })
})
