import type { ComplianceExpr, ComplianceRef, ComplianceRule } from "@/lib/api"
import { hasText } from "@/lib/filter-expr"
import {
  exprSummary,
  ruleSummary,
} from "@/components/compliance/compliance-shared"

/** What a rule looks for, on one line: the word it starts with, and the rest. */
export interface RuleLine {
  word: string
  text: string
}

type Refs = Record<string, ComplianceRef>
type Has = Extract<ComplianceExpr, { kind: "has" }>

const SHOWN = 3
/** What only narrows a name down, too much for one line. */
const DETAILS = ["publisher"]
const NAMES = ["names", "products", "applications", "groups"]
const BEFORE: Record<string, string> = { port: "open " }

const LINE = 45

/** "A, B or C", "A, B or 10 more": as many names as a line of the list holds. */
export function shortList(names: string[]): string {
  const all = [...new Set(names.filter(Boolean))]
  if (all.length > SHOWN + 1) {
    let n = SHOWN
    while (n > 1 && all.slice(0, n).join(", ").length > LINE) n--
    return `${all.slice(0, n).join(", ")} or ${all.length - n} more`
  }
  if (all.length < 2) return all.join("")
  return `${all.slice(0, -1).join(", ")} or ${all[all.length - 1]}`
}

const fieldName = (key: string) => key.replace(/_id$/, "").replace(/_/g, " ")

const nameOf = (x: unknown, refs: Refs): string => {
  const ref = refs[String(x)] as ComplianceRef | undefined
  return (ref?.name ?? String(x)).replace(/[\s(.*]+$/, "")
}

/** What one condition asks for: each name of its own, unless more is asked of them. */
function items(e: Has, refs: Refs): string[] {
  const given = Object.entries(e.match).filter(
    ([k, v]) =>
      !DETAILS.includes(k) &&
      v !== undefined &&
      !(Array.isArray(v) && !v.length)
  )
  const names = given.flatMap(([k, v]) =>
    NAMES.includes(k) && Array.isArray(v) ? v.map((x) => nameOf(x, refs)) : []
  )
  if (e.field !== "dotnet" && names.length) {
    if (given.every(([k]) => NAMES.includes(k))) return names
    // The names with the rest behind them: "Chrome or Firefox older than 150".
    const match = {
      ...Object.fromEntries(given.filter(([k]) => !NAMES.includes(k))),
      names: [shortList(names)],
    }
    return [hasText({ ...e, match }, refs)]
  }
  return [(BEFORE[e.field] ?? "") + hasText(e, refs)]
}

/** One part that asks only what a host has. null: it needs the long words. */
function hasPart(
  e: ComplianceExpr,
  refs: Refs
): { no: boolean; text: string } | null {
  if (e.kind === "has") {
    if (e.field === "interface") {
      const text = hasText({ ...e, negated: false }, refs)
      return text.startsWith("Has ")
        ? { no: e.negated, text: text.slice(4) }
        : null
    }
    return { no: e.negated, text: shortList(items(e, refs)) }
  }
  if (e.kind !== "group") return null
  const leaves = e.terms.filter((t): t is Has => t.kind === "has")
  if (leaves.length !== e.terms.length) return null
  if (leaves.some((t) => t.field === "interface")) return null
  const no = leaves.every((t) => t.negated)
  // "A or B is there", and turned round "neither A nor B".
  if (no ? e.op !== "and" : e.op !== "or" || leaves.some((t) => t.negated))
    return null
  return { no, text: shortList(leaves.flatMap((t) => items(t, refs))) }
}

/** "site and role" for conditions that only ask that fields are set. */
function setFields(e: ComplianceExpr, set: boolean): string | null {
  const terms = e.kind === "group" && e.op === "and" ? e.terms : [e]
  if (!terms.every((t) => t.kind === "empty" && t.negated === set)) return null
  return terms
    .map((t) => exprSummary(t).replace(/ (set|empty)$/, ""))
    .join(", ")
}

function split(e: ComplianceExpr, refs: Refs) {
  const whole = hasPart(e, refs)
  if (whole) return { parts: [whole], rest: [] as ComplianceExpr[] }
  if (e.kind !== "group" || e.op !== "and") return null
  const asks = (t: ComplianceExpr): boolean =>
    t.kind === "has" || (t.kind === "group" && t.terms.some(asks))
  const parts = e.terms.filter(asks).map((t) => hasPart(t, refs))
  if (!parts.length || parts.some((p) => !p)) return null
  return {
    parts: parts as { no: boolean; text: string }[],
    rest: e.terms.filter((t) => !asks(t)),
  }
}

const where = (terms: ComplianceExpr[], refs: Refs) =>
  terms.length
    ? `, where ${exprSummary({ kind: "group", op: "and", terms }, refs)}`
    : ""

function line(
  e: ComplianceExpr,
  refs: Refs,
  words: { has: string; hasNot: string; other: string }
): RuleLine {
  const got = split(e, refs)
  if (!got) return { word: words.other, text: exprSummary(e, refs) }
  const yes = got.parts.filter((p) => !p.no).map((p) => p.text)
  const no = got.parts.filter((p) => p.no).map((p) => p.text)
  const rest = where(got.rest, refs)
  return yes.length
    ? {
        word: words.has,
        text:
          yes.join(" and ") + no.map((t) => `, but not ${t}`).join("") + rest,
      }
    : { word: words.hasNot, text: no.join(" or ") + rest }
}

/** Of a rule that tags: "Has TeamViewer, RustDesk or Splashtop". */
export const tagRuleLine = (e: ComplianceExpr, refs: Refs = {}): RuleLine =>
  line(e, refs, { has: "Has", hasNot: "Does not have", other: "Where" })

/** Of a check: "Must have an antivirus, where role is PC". */
export function checkLine(r: ComplianceRule): RuleLine {
  const scope = r.scope ? where([r.scope], r.refs) : ""
  const and = (l: RuleLine) => ({ ...l, text: l.text + scope })
  switch (r.check_type) {
    case "expression": {
      if (!r.condition) break
      const set = setFields(r.condition, true)
      if (set) return and({ word: "Must have", text: set })
      const empty = setFields(r.condition, false)
      if (empty) return and({ word: "Must not have", text: empty })
      return and(
        line(r.condition, r.refs, {
          has: "Must have",
          hasNot: "Must not have",
          other: "Must be true:",
        })
      )
    }
    case "required":
      return and({ word: "Must have", text: fieldName(r.field) })
    case "forbidden":
      return and({ word: "Must not have", text: fieldName(r.field) })
    case "required_tag":
      return and({ word: "Must have", text: `the tag ${r.tag}` })
    case "required_cf":
      return and({ word: "Must have", text: r.cf_key })
  }
  const text = ruleSummary({ ...r, scope: null })
  return and(
    /^(at least|power supplies|no open)/.test(text)
      ? { word: "Must have", text }
      : { word: "", text: text.charAt(0).toUpperCase() + text.slice(1) }
  )
}
