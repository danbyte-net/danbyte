import { describe, expect, it } from "vitest"

import type { SitePlan, SitePlanBlock, SitePlanPrefixRow } from "@/lib/api"
import {
  MIN_BAND,
  cidrSpan,
  holes,
  insideNote,
  makeScale,
  pieces,
  siteBars,
  thin,
} from "./address-map"

const span = (cidr: string) => cidrSpan(cidr)!
let n = 0
const row = (
  cidr: string,
  patch: Partial<SitePlanPrefixRow> = {}
): SitePlanPrefixRow => ({
  kind: "prefix",
  id: `p${n++}`,
  cidr,
  family: cidr.includes(":") ? 6 : 4,
  prefixlen: Number(cidr.split("/")[1]),
  vrf: null,
  site: null,
  site_id: "s1",
  role: null,
  status: null,
  vlan: null,
  description: "",
  used_pct: null,
  used_by: null,
  largest_free: null,
  reserved: false,
  prefixes: 0,
  empty: true,
  spans: [],
  permissions: { change: true, add_child: true },
  ...patch,
})
const gap = (cidr: string) => ({
  kind: "gap" as const,
  cidr,
  prefixlen: Number(cidr.split("/")[1]),
  family: 4 as const,
  whole: false,
})
const block = (
  cidr: string,
  children: SitePlanBlock["children"] = [],
  patch: Partial<SitePlanBlock> = {}
): SitePlanBlock => ({
  ...row(cidr),
  children,
  nested: [],
  children_more: 0,
  gaps_more: 0,
  ...patch,
})
const plan = (
  blocks: SitePlanBlock[],
  groups: [string, string, SitePlanBlock[]][]
): SitePlan => ({
  site: { id: "s1", name: "North" },
  blocks,
  blocks_more: 0,
  unlabelled: false,
  totals: [],
  roles: [],
  groups: groups.map(([first, last, bs]) => ({
    vrf: null,
    family: 4,
    first,
    last,
    size: "",
    blocks: bs.map((b) => b.id),
  })),
})

describe("makeScale", () => {
  it("follows size when everything has room", () => {
    const x = makeScale(span("10.0.0.0/24"), [], 256)
    expect(x(span("10.0.0.64/26").start)).toBe(64)
    expect(x(span("10.0.0.0/24").end + 1n)).toBe(256)
  })

  it("keeps a tiny block wide enough and the ends in place", () => {
    const tiny = span("10.20.56.0/29")
    const x = makeScale(
      span("10.20.0.0/18"),
      [
        { ...span("10.20.0.0/19"), min: 36 },
        { ...tiny, min: 36 },
      ],
      1000
    )
    expect(x(tiny.end + 1n) - x(tiny.start)).toBeCloseTo(36)
    expect(x(span("10.20.0.0/18").end + 1n)).toBeCloseTo(1000)
    // Still in address order, the /19 still about half.
    expect(x(span("10.20.32.0/20").start)).toBeGreaterThan(450)
  })

  it("holds for IPv6 and for more floors than width", () => {
    const x = makeScale(
      span("2001:db8::/32"),
      [
        { ...span("2001:db8::/127"), min: 90 },
        { ...span("2001:db8:8000::/33"), min: 90 },
      ],
      100
    )
    const w =
      x(span("2001:db8::/127").end + 1n) - x(span("2001:db8::/127").start)
    expect(w).toBeGreaterThan(20)
    expect(x(span("2001:db8::/32").end + 1n)).toBeCloseTo(100)
  })
})

it("thins to the largest and the runs between them", () => {
  const all = [
    "10.0.0.0/24",
    "10.0.1.0/30",
    "10.0.1.4/30",
    "10.0.2.0/24",
    "10.0.3.0/30",
  ].map(span)
  expect(thin(all, 5)).toHaveLength(5)
  expect(
    thin(all, 4).map((t) => (t.kind === "one" ? 1 : t.items.length))
  ).toEqual([1, 4])
})

it("finds the space no row covers", () => {
  expect(
    holes(span("10.0.0.0/24"), [span("10.0.0.0/26"), span("10.0.0.128/26")])
  ).toEqual([span("10.0.0.64/26"), span("10.0.0.192/26")])
  expect(holes(span("10.0.0.0/24"), [span("10.0.0.0/24")])).toEqual([])
})

it("joins free blocks that touch, under the largest", () => {
  const got = pieces(
    block("10.0.0.0/24", [
      row("10.0.0.0/28"),
      gap("10.0.0.16/28"),
      gap("10.0.0.32/27"),
      gap("10.0.0.64/26"),
      row("10.0.0.128/26"),
      gap("10.0.0.192/26"),
    ])
  )
  expect(got.map((p) => p.row.cidr)).toEqual([
    "10.0.0.0/28",
    "10.0.0.64/26",
    "10.0.0.128/26",
    "10.0.0.192/26",
  ])
})

it("draws joined blocks on one bar and a small far one in reach", () => {
  const a = block("10.20.0.0/18", [row("10.20.0.0/19"), row("10.20.32.0/19")])
  const b = block("10.20.64.0/20")
  const far = block("10.90.0.0/29")
  const bars = siteBars(
    plan(
      [a, b, far],
      [
        ["10.20.0.0", "10.20.79.255", [a, b]],
        ["10.90.0.0", "10.90.0.7", [far]],
      ]
    ),
    1200
  )
  expect(bars.map((x) => x.parts.length)).toEqual([2, 1])
  expect(bars[0].width).toBe(1200)
  expect(bars[0].x(span("10.20.64.0/20").start)).toBeCloseTo(960)
  expect(bars[1].width).toBeGreaterThanOrEqual(MIN_BAND)
  expect(bars[1].width).toBeLessThan(300)
})

it("never draws more than fits, however many there are", () => {
  const many = block(
    "10.0.0.0/8",
    Array.from({ length: 512 }, (_, i) => row(`10.${i >> 8}.${i & 255}.0/24`))
  )
  const [bar] = siteBars(
    plan([many], [["10.0.0.0", "10.255.255.255", [many]]]),
    1200
  )
  const part = bar.parts[0]
  if (part.kind !== "block") throw new Error("a block")
  expect(part.pieces.length).toBeLessThanOrEqual(1200 / MIN_BAND + 1)
  const held = part.pieces.reduce(
    (k, p) => k + (p.kind === "one" ? 1 : p.items.length),
    0
  )
  expect(held).toBe(512)
})

it("says what a prefix holds", () => {
  expect(insideNote({ prefixes: 0, empty: true })).toBe("Nothing in it yet")
  expect(insideNote({ prefixes: 1, empty: false })).toBe("1 prefix inside")
  // Addresses only, or a prefix the reader may not view.
  expect(insideNote({ prefixes: 0, empty: false })).toBe("In use")
})
