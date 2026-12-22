import { useState } from "react"

import type { RuleCheckRow, RuleChecks } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { ObjectLink, RuleLink } from "@/components/columns/compliance-columns"

// What a change would do to the compliance rules, before it is live: on a
// change set's page and before a planned change is applied.

type Row = RuleCheckRow & { what: "blocks" | "fails" | "unsure" | "passes" }

const WHAT: Record<
  Row["what"],
  {
    label: string
    variant: "destructive" | "warning" | "outline" | "success"
  }
> = {
  blocks: { label: "Blocks", variant: "destructive" },
  fails: { label: "Would fail", variant: "warning" },
  unsure: { label: "Would be unknown", variant: "outline" },
  passes: { label: "Would pass", variant: "success" },
}

/** Rows a list shows before "Show all". */
const FOLDED = 5

export function ruleCheckRows(checks: RuleChecks): Row[] {
  return [
    ...checks.failing.map((r) => ({
      ...r,
      what: r.blocks ? ("blocks" as const) : ("fails" as const),
    })),
    ...checks.unsure.map((r) => ({ ...r, what: "unsure" as const })),
    ...checks.fixed.map((r) => ({ ...r, what: "passes" as const })),
  ]
}

export function hasRuleNews(
  checks: RuleChecks | null | undefined
): checks is RuleChecks {
  return (
    !!checks &&
    (checks.failing.length > 0 ||
      checks.unsure.length > 0 ||
      checks.fixed.length > 0 ||
      checks.skipped.length > 0 ||
      checks.hidden > 0)
  )
}

const COLUMNS: SimpleColumn<Row>[] = [
  {
    id: "what",
    header: "Compliance",
    cell: (r) => (
      <Badge variant={WHAT[r.what].variant}>{WHAT[r.what].label}</Badge>
    ),
  },
  {
    id: "object",
    header: "Object",
    cell: (r) =>
      r.live && r.object_id ? (
        <ObjectLink
          objectType={r.object_type}
          id={r.object_id}
          label={r.object}
        />
      ) : (
        <span className="font-mono font-medium">{r.object}</span>
      ),
  },
  {
    id: "rule",
    header: "Rule",
    cell: (r) => <RuleLink id={r.rule_id} name={r.rule} muted />,
  },
  {
    id: "detail",
    header: "Why",
    flex: true,
    cell: (r) => <span className="text-muted-foreground">{r.detail}</span>,
  },
]

/** The rules a change would newly fail, can't tell any more, or newly meet. */
export function RuleCheckTable({ checks }: { checks: RuleChecks }) {
  const [all, setAll] = useState(false)
  const rows = ruleCheckRows(checks)
  // Newly passing is good news: it waits behind the button.
  const news = rows.filter((r) => r.what !== "passes")
  const first = (news.length ? news : rows).slice(0, FOLDED)
  const shown = all ? rows : first
  const notes = [
    checks.hidden > 0 && `${checks.hidden.toLocaleString()} more you can’t see`,
    checks.partial && "Not every object was checked",
    ...checks.skipped.map((s) => `${s.rule} was not checked: ${s.reason}`),
  ].filter(Boolean)
  return (
    <div className="grid gap-1.5">
      {rows.length > 0 && (
        <SimpleTable
          columns={COLUMNS}
          data={shown}
          getRowKey={(r) => `${r.what}:${r.rule_id}:${r.object_id ?? r.object}`}
        />
      )}
      {(rows.length > first.length || notes.length > 0) && (
        <div className="flex flex-wrap items-center gap-x-3 text-[13px] text-muted-foreground">
          {rows.length > first.length && (
            <Button
              variant="ghost"
              size="sm"
              className="h-7 px-2"
              onClick={() => setAll(!all)}
            >
              {all ? "Show less" : `Show all ${rows.length}`}
            </Button>
          )}
          {!all && news.length > 0 && checks.fixed.length > 0 && (
            <span>{checks.fixed.length.toLocaleString()} would pass</span>
          )}
          {notes.map((n) => (
            <span key={String(n)}>{n}</span>
          ))}
        </div>
      )}
    </div>
  )
}
