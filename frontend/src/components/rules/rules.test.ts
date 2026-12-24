import { describe, expect, it } from "vitest"

import type { ComplianceExpr, ComplianceRule, Tag, TagRule } from "@/lib/api"
import { resultOf } from "@/components/columns/rule-columns"

import { checkLine, shortList, tagRuleLine } from "./rule-words"
import { findRules, isKind, isOn, joinRules } from "./rules"
import type { RuleResults } from "./rules"

const has = (
  match: Record<string, unknown>,
  negated = false,
  field = "package"
) => ({ kind: "has", field, match, negated }) as ComplianceExpr
const group = (op: "and" | "or", ...terms: ComplianceExpr[]) =>
  ({ kind: "group", op, terms }) as ComplianceExpr
const role = {
  kind: "cmp",
  field: "role",
  cmp: "in",
  values: ["r1"],
} as unknown as ComplianceExpr
const refs = { r1: { name: "Server" } }
const says = (l: { word: string; text: string }) => `${l.word} ${l.text}`.trim()

describe("what a rule looks for, on one line", () => {
  it("shortens a long list", () => {
    expect(shortList(["A"])).toBe("A")
    expect(shortList(["A", "B", "A"])).toBe("A or B")
    expect(shortList(["A", "B", "C", "D"])).toBe("A, B, C or D")
    expect(shortList(["A", "B", "C", "D", "E"])).toBe("A, B, C or 2 more")
    const long = ["TeamViewer", "TeamViewer Host", "Chrome Remote Desktop Host"]
    expect(shortList([...long, "D", "E"])).toBe(
      "TeamViewer, TeamViewer Host or 3 more"
    )
  })

  it("says what a host has", () => {
    const tag = (e: ComplianceExpr) => says(tagRuleLine(e, refs))
    expect(tag(has({ names: ["TeamViewer*", "Mozilla Firefox (*"] }))).toBe(
      "Has TeamViewer or Mozilla Firefox"
    )
    expect(tag(group("or", has({ names: ["A"] }), has({ names: ["B"] })))).toBe(
      "Has A or B"
    )
    expect(tag(has({ names: ["A"] }, true))).toBe("Does not have A")
    expect(tag(group("and", has({ names: ["A"] }), role))).toBe(
      "Has A, where role is Server"
    )
    expect(
      tag(group("and", has({ names: ["A"] }), has({ names: ["B"] }, true)))
    ).toBe("Has A, but not B")
    expect(tag(has({ names: ["A"], version: { cmp: "lt", value: "8" } }))).toBe(
      "Has A older than 8"
    )
    expect(tag(role)).toBe("Where role is Server")
    // Too mixed for a short line: all of it.
    expect(tag(group("or", has({ names: ["A"] }), role))).toBe(
      "Where A or role is Server"
    )
  })

  it("says what must be so", () => {
    expect(
      says(
        checkLine({
          check_type: "required",
          field: "site_id",
        } as ComplianceRule)
      )
    ).toBe("Must have site")
    const check = (c: Partial<ComplianceRule>) =>
      says(
        checkLine({
          check_type: "expression",
          scope: null,
          refs,
          ...c,
        } as ComplianceRule)
      )
    expect(
      check({
        condition: group(
          "and",
          has({ names: ["A"] }, true),
          has({ names: ["B"] }, true)
        ),
      })
    ).toBe("Must not have A or B")
    expect(check({ condition: has({ names: ["A"] }), scope: role })).toBe(
      "Must have A, where role is Server"
    )
    expect(
      check({
        condition: {
          kind: "empty",
          field: "serial_number",
          negated: true,
        },
      })
    ).toBe("Must have serial number")
    expect(check({ check_type: "required", field: "serial_number" })).toBe(
      "Must have serial number"
    )
    expect(check({ check_type: "software_target" })).toBe(
      "Version must be the platform target"
    )
  })
})

const tag = (name: string) => ({ id: name, name, color: "" }) as unknown as Tag
const tagRule = (id: string, more: Partial<TagRule> = {}) =>
  ({
    id,
    name: id,
    enabled: true,
    error: "",
    condition: has({ names: [`${id} program`] }),
    refs: {},
    steps: [{ id: "s", version: null, tags: [tag("red")] }],
    hosts: 13,
    ...more,
  }) as TagRule
const check = (id: string, more: Partial<ComplianceRule> = {}) =>
  ({
    id,
    name: id,
    enabled: true,
    check_type: "required",
    field: "name",
    scope: null,
    refs: {},
    severity: "warning",
    object_types: ["device"],
    ...more,
  }) as ComplianceRule

describe("two kinds in one list", () => {
  const made = check("T not allowed", { made_from: { id: "T", name: "T" } })

  it("puts a tag rule and the check made from it on one line", () => {
    const rows = joinRules([tagRule("T")], [made, check("B")])
    expect(rows.map((r) => [r.name, !!r.tag, !!r.check])).toEqual([
      ["B", false, true],
      ["T", true, true],
    ])
    expect(rows.filter((r) => isKind(r, "tags"))).toHaveLength(1)
    expect(rows.filter((r) => isKind(r, "checks"))).toHaveLength(2)
  })

  it("keeps a check whose tag rule the reader does not see", () => {
    expect(joinRules([], [made]).map((r) => r.name)).toEqual(["T not allowed"])
  })

  it("counts a check that sets a tag as both", () => {
    const [row] = joinRules([], [check("C", { pass_tags: [tag("ok")] })])
    expect([isKind(row, "tags"), isKind(row, "checks")]).toEqual([true, true])
  })

  it("finds by name, program and tag", () => {
    const rows = joinRules([tagRule("T")], [made, check("B")])
    for (const q of ["not allowed", "t program", "RED"])
      expect(findRules(rows, q).map((r) => r.name)).toEqual(["T"])
  })

  it("names one number", () => {
    const results = {
      checks: new Map([
        [
          "T not allowed",
          { id: "", object_type: "device", violations: 6, open: 6, unknown: 2 },
        ],
      ]),
      notChecked: { T: 4 },
    } as unknown as RuleResults
    const say = (t: TagRule[], c: ComplianceRule[]) => {
      const r = resultOf(joinRules(t, c)[0], results)
      return [r.text, r.unsure]
    }
    expect(say([tagRule("T")], [made])).toEqual(["13 hosts", 4])
    expect(say([tagRule("T", { enabled: false })], [made])).toEqual([
      "6 devices fail",
      2,
    ])
    const off = joinRules(
      [tagRule("T", { enabled: false })],
      [{ ...made, enabled: false }]
    )[0]
    expect([resultOf(off, results).text, isOn(off)]).toEqual(["-", false])
  })
})
