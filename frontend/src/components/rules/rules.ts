import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type {
  ComplianceRule,
  ComplianceRuleResult,
  ComplianceSummary,
  Tag,
  TagRule,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import {
  exprSummary,
  invalidateCompliance,
  ruleSummary,
} from "@/components/compliance/compliance-shared"

import { checkLine, tagRuleLine } from "./rule-words"
import type { RuleLine } from "./rule-words"

export type RuleKind = "all" | "tags" | "checks"

/** One line of the list: a rule that tags, a check, or a tag rule with the check that
 * was made from it. */
export interface RuleRow {
  id: string
  name: string
  tag?: TagRule
  check?: ComplianceRule
  line: RuleLine
}

/** Both kinds as one list, by name. A check that follows a tag rule is on its line. */
export function joinRules(
  tagRules: TagRule[],
  checks: ComplianceRule[]
): RuleRow[] {
  const made = new Map(checks.map((c) => [c.made_from?.id, c]))
  const known = new Set(tagRules.map((t) => t.id))
  const rows: RuleRow[] = [
    ...tagRules.map((tag) => ({
      id: tag.id,
      name: tag.name,
      tag,
      check: made.get(tag.id),
      line: tagRuleLine(tag.condition, tag.refs),
    })),
    ...checks
      .filter((c) => !c.made_from || !known.has(c.made_from.id))
      .map((check) => ({
        id: check.id,
        name: check.name,
        check,
        line: checkLine(check),
      })),
  ]
  return rows.sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { numeric: true })
  )
}

/** The tags a line can set, the ones of its check too. */
export const tagsOf = (r: RuleRow): Tag[] => [
  ...(r.tag?.steps.flatMap((s) => s.tags) ?? []),
  ...(r.check?.fail_tags ?? []),
  ...(r.check?.pass_tags ?? []),
]

export const isKind = (r: RuleRow, kind: RuleKind): boolean =>
  kind === "all" || (kind === "checks" ? !!r.check : tagsOf(r).length > 0)

export const isOn = (r: RuleRow): boolean =>
  !!(r.tag?.enabled || r.check?.enabled)

/** All it looks for, not shortened. */
export const looksFor = (r: RuleRow): string =>
  r.tag
    ? exprSummary(r.tag.condition, r.tag.refs)
    : r.check
      ? ruleSummary(r.check)
      : ""

export function findRules(rows: RuleRow[], text: string): RuleRow[] {
  const q = text.trim().toLowerCase()
  if (!q) return rows
  return rows.filter((r) =>
    [
      r.name,
      r.check?.name ?? "",
      r.line.text,
      looksFor(r),
      ...tagsOf(r).map((t) => t.name),
    ].some((s) => s.toLowerCase().includes(q))
  )
}

/** Both lists, each asked for only by who may view it. */
export function useRules() {
  const { canDo } = useMe()
  const seesTags = canDo("tag", "view")
  const seesChecks = canDo("compliancerule", "view")
  const tags = useQuery({
    queryKey: ["tag-rules"],
    queryFn: () => apiAll<TagRule>("/api/tag-rules/"),
    enabled: seesTags,
    // A rule that was just switched on is checked in the background.
    refetchInterval: (q) =>
      q.state.data?.results.some((r) => r.enabled && !r.error && !r.checked_at)
        ? 3000
        : false,
  })
  const checks = useQuery({
    queryKey: ["compliance-rules"],
    queryFn: () => apiAll<ComplianceRule>("/api/compliance-rules/"),
    enabled: seesChecks,
  })
  const ready = (!seesTags || !!tags.data) && (!seesChecks || !!checks.data)
  const rows = useMemo(
    () =>
      ready
        ? joinRules(tags.data?.results ?? [], checks.data?.results ?? [])
        : [],
    [ready, tags.data, checks.data]
  )
  const failed = [tags, checks].find((q) => q.isError)
  return {
    rows,
    seesTags,
    seesChecks,
    ready,
    query: {
      isLoading: !ready && !failed,
      isError: !!failed,
      error: failed?.error,
    },
  }
}

/** What each rule finds now. Worked out when asked, so it comes after the rows. */
export function useRuleResults({
  seesTags,
  seesChecks,
}: {
  seesTags: boolean
  seesChecks: boolean
}) {
  const summary = useQuery({
    queryKey: ["compliance-summary"],
    queryFn: () => api<ComplianceSummary>("/api/compliance/summary/"),
    refetchOnWindowFocus: false,
    enabled: seesChecks,
  })
  const hosts = useQuery({
    queryKey: ["tag-rules", "results"],
    queryFn: () =>
      api<{ not_checked: Record<string, number> }>("/api/tag-rules/results/"),
    refetchOnWindowFocus: false,
    enabled: seesTags,
  })
  return useMemo(
    () => ({
      checks: new Map<string, ComplianceRuleResult>(
        (summary.data?.rules ?? []).map((r) => [r.id, r])
      ),
      notChecked: hosts.data?.not_checked ?? {},
      pending: summary.isLoading,
      failed: summary.isError,
    }),
    [summary.data, summary.isLoading, summary.isError, hosts.data]
  )
}
export type RuleResults = ReturnType<typeof useRuleResults>

/** Everything that shows a rule, or a tag of one. */
export function invalidateRules(qc: QueryClient) {
  for (const key of [
    "tag-rules",
    "tag-rule",
    "tag-rule-hosts",
    "tag-rules-ready-made",
    "compliance-rules",
    "compliance-rule",
  ])
    void qc.invalidateQueries({ queryKey: [key] })
  invalidateCompliance(qc)
}
