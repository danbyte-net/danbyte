import { queryOptions } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { ConfigLine, ConfigMarkRule, ConfigMarks } from "@/lib/api"
import { SEVERITY_RANK } from "@/components/compliance/compliance-shared"

/** The types whose configuration rules look at. */
export type ConfigOwner = "device" | "virtualmachine"

/** Where the configuration rules fail on one object: one call for the whole
 * page. It needs view on compliance rules. */
export const configMarks = (type: ConfigOwner, id: string) =>
  queryOptions({
    queryKey: ["object-compliance", "config-marks", type, id],
    queryFn: () =>
      api<ConfigMarks>(`/api/compliance/objects/${type}/${id}/config-marks/`),
  })

/** `?line=` of a page with a Config tab. */
export function lineSearch(line: unknown): { line?: number } {
  const n = Number(line)
  return Number.isSafeInteger(n) && n > 0 ? { line: n } : {}
}

/** What one rule says of one line. */
export interface LineMark {
  rule: ConfigMarkRule
  /** Missing under this line. */
  missing?: ConfigLine[]
  /** What this line must be. */
  must?: ConfigLine[]
  /** This line must not be there. */
  extra?: boolean
}

/** `{line: what the rules say of it}`, in the order of the lines. */
export function marksByLine(rules: ConfigMarkRule[]): Map<number, LineMark[]> {
  const out = new Map<number, LineMark[]>()
  // One entry for a rule on a line, with all it says of it.
  const add = (n: number, mark: LineMark) => {
    const marks = out.get(n) ?? []
    const last = marks.at(-1)
    out.set(
      n,
      last?.rule === mark.rule
        ? [...marks.slice(0, -1), { ...last, ...mark }]
        : [...marks, mark]
    )
  }
  const worst = [...rules].sort(
    (a, b) => SEVERITY_RANK[b.severity] - SEVERITY_RANK[a.severity]
  )
  for (const rule of worst) {
    for (const n of rule.extra) add(n, { rule, extra: true })
    for (const [n, which] of rule.other)
      add(n, { rule, must: which.map((i) => rule.texts[i]) })
    for (const [n, which] of rule.under)
      add(n, { rule, missing: which.map((i) => rule.texts[i]) })
  }
  return new Map([...out].sort(([a], [b]) => a - b))
}
