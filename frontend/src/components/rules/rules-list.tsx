import { useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { ChevronDown } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useListSearch, useSearchWriter, useUrlSearch } from "@/lib/url-filters"
import { useMe } from "@/lib/use-me"
import { ruleListColumns } from "@/components/columns/rule-columns"
import {
  SEVERITY_RANK,
  SeverityBadge,
} from "@/components/compliance/compliance-shared"
import { RulePackDialog, useRulePacks } from "@/components/compliance/rule-pack"
import { WhatIsWhatDialog } from "@/components/compliance/what-is-what"
import { DataTable, selectionColumn } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

import { AddRule } from "./add-rule"
import { RuleDialog } from "./rule-dialog"
import { RulesBulkBar } from "./rules-bulk-bar"
import {
  findRules,
  invalidateRules,
  isKind,
  isOn,
  useRuleResults,
  useRules,
} from "./rules"
import type { RuleKind, RuleRow } from "./rules"

const severityOf = (r: RuleRow) =>
  r.check ? SEVERITY_RANK[r.check.severity] : 0

type Grouping = "none" | "severity" | "type"
const GROUPS: { value: Grouping; label: string }[] = [
  { value: "none", label: "None" },
  { value: "severity", label: "Severity" },
  { value: "type", label: "Object type" },
]

/** The rules of a tenant, both kinds: `/rules`, and as `only="tags"` under
 * *Tags → Automatic* the ones that set tags. */
export function RulesList({ only }: { only?: "tags" }) {
  const { canDo } = useMe()
  const search = useListSearch()
  const write = useSearchWriter()
  const [find, setFind] = useUrlSearch()
  const { rows, seesTags, seesChecks, ready, query } = useRules()
  const results = useRuleResults({ seesTags, seesChecks })
  const [deleting, setDeleting] = useState<RuleRow | null>(null)
  const [turningOff, setTurningOff] = useState<RuleRow | null>(null)
  const [picked, setPicked] = useState<RuleRow[]>([])
  const [pack, setPack] = useState(false)
  const [places, setPlaces] = useState(false)
  const mayTag = canDo("tag", "change")
  const mayCheck = canDo("compliancerule", "change")
  const mayDeleteCheck = canDo("compliancerule", "delete")
  const mayPack = canDo("compliancerule", "add") || mayCheck

  const kind: RuleKind =
    only ??
    (search.kind === "tags" || search.kind === "checks" ? search.kind : "all")
  const by: Grouping =
    search.by === "severity" || search.by === "type" ? search.by : "none"
  const both = seesTags && seesChecks
  const shown = useMemo(() => {
    const found = findRules(
      rows.filter((r) => isKind(r, kind)),
      find
    )
    // The groups come in the order of the rows: the worst first.
    return by === "severity"
      ? [...found].sort((a, b) => severityOf(b) - severityOf(a))
      : found
  }, [rows, kind, find, by])
  const count = (k: RuleKind) =>
    ready ? rows.filter((r) => isKind(r, k)).length : null

  const turnOn = useTurnOn()
  const columns = useMemo(
    () => [
      selectionColumn<RuleRow>(),
      ...ruleListColumns({
        results,
        mayTag,
        mayCheck,
        mayDeleteCheck,
        onSwitch: (r, on) => (on ? turnOn(r) : setTurningOff(r)),
        onDelete: setDeleting,
      }),
    ],
    [results, mayTag, mayCheck, mayDeleteCheck, turnOn]
  )

  return (
    <ListPageShell
      title={only ? "Automatic tags" : "Rules"}
      embedded={!!only}
      tabs={
        !only &&
        both && (
          <SegmentedTabs<RuleKind>
            className="ml-2"
            value={kind}
            onValueChange={(k) =>
              write((s) => ({ ...s, kind: k === "all" ? undefined : k }))
            }
            items={[
              { value: "all", label: "All", count: count("all") },
              { value: "tags", label: "Tags", count: count("tags") },
              { value: "checks", label: "Checks", count: count("checks") },
            ]}
          />
        )
      }
      search={{
        value: find,
        onChange: setFind,
        placeholder: "Filter by rule, program or tag…",
      }}
      add={<AddRule onPack={() => setPack(true)} />}
      actions={
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button size="sm" variant="outline">
              More
              {mayPack && <PackUpdates />}
              <ChevronDown className="h-3.5 w-3.5" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="min-w-48">
            {seesTags && (
              <DropdownMenuItem asChild>
                <Link to="/tag-rules/ready-made">Ready-made rules</Link>
              </DropdownMenuItem>
            )}
            {mayPack && (
              <>
                <DropdownMenuItem onSelect={() => setPack(true)}>
                  Rule pack
                  <PackUpdates />
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setPlaces(true)}>
                  What is what
                </DropdownMenuItem>
              </>
            )}
            {(seesTags || mayPack) && <DropdownMenuSeparator />}
            <DropdownMenuLabel>Group by</DropdownMenuLabel>
            <DropdownMenuRadioGroup
              value={by}
              onValueChange={(v) =>
                write((s) => ({ ...s, by: v === "none" ? undefined : v }))
              }
            >
              {GROUPS.filter((g) => seesChecks || g.value !== "severity").map(
                (g) => (
                  <DropdownMenuRadioItem key={g.value} value={g.value}>
                    {g.label}
                  </DropdownMenuRadioItem>
                )
              )}
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      }
      query={query}
    >
      {!seesTags && !seesChecks ? (
        <EmptyState title="You don't have the right to view rules." />
      ) : rows.filter((r) => isKind(r, kind)).length === 0 ? (
        <Nothing kind={kind} seesTags={seesTags} seesChecks={seesChecks} />
      ) : (
        <DataTable
          // Grouping is fixed when the table mounts.
          key={by}
          data={shown}
          columns={columns}
          flexColumn="rule"
          tableId="rules"
          selectedRows={picked}
          onSelectedRowsChange={setPicked}
          exportName="rules"
          exportTitle={only ? "Automatic tags" : "Rules"}
          rowClassName={(r) =>
            isOn(r) ? undefined : "[&>td:not(:last-child)]:opacity-55"
          }
          groupBy={
            by === "severity"
              ? "severity"
              : by === "type"
                ? "applies"
                : undefined
          }
          renderGroupHeader={({ value, count: n, sampleRow }) => (
            <span className="inline-flex items-center gap-2 tracking-normal normal-case">
              {by === "severity" && sampleRow.check ? (
                <SeverityBadge severity={sampleRow.check.severity} />
              ) : (
                <span className="text-[13px] font-medium text-foreground">
                  {by === "severity" ? "No severity" : String(value)}
                </span>
              )}
              <Badge variant="secondary">
                {n} rule{n === 1 ? "" : "s"}
              </Badge>
            </span>
          )}
        />
      )}
      <RulesBulkBar
        selected={picked}
        rows={rows}
        onCleared={() => setPicked([])}
      />
      <RuleDialog
        what="delete"
        target={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
      <RuleDialog
        what="off"
        target={turningOff}
        onOpenChange={(o) => !o && setTurningOff(null)}
      />
      <RulePackDialog open={pack} onOpenChange={setPack} />
      <WhatIsWhatDialog open={places} onOpenChange={setPlaces} />
    </ListPageShell>
  )
}

/** How many rules of the pack have something new. */
function PackUpdates() {
  const packs = useRulePacks()
  const n = (packs.data?.packs ?? []).reduce((sum, p) => sum + p.updates, 0)
  if (!n) return null
  return (
    <Badge variant="secondary">
      {n} update{n === 1 ? "" : "s"}
    </Badge>
  )
}

function Nothing({
  kind,
  seesTags,
  seesChecks,
}: {
  kind: RuleKind
  seesTags: boolean
  seesChecks: boolean
}) {
  const tags =
    "A rule can tag devices and virtual machines by what is on them, such as TeamViewer."
  const checks =
    "A rule can check that something is right, such as every PC has an antivirus."
  const about = [
    seesTags && kind !== "checks" && tags,
    seesChecks && kind !== "tags" && checks,
  ].filter(Boolean)
  return (
    <EmptyState
      title={
        kind === "tags"
          ? "No rule sets a tag yet."
          : kind === "checks"
            ? "No checks yet."
            : "No rules yet."
      }
    >
      {about.map((line) => (
        <p key={line as string}>{line}</p>
      ))}
    </EmptyState>
  )
}

/** Turns a rule on again, with the check that was made from it. Asks nothing: it takes
 * nothing away. */
function useTurnOn() {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const m = useMutation({
    mutationFn: (r: RuleRow) =>
      api(
        r.tag && canDo("tag", "change")
          ? `/api/tag-rules/${r.tag.id}/`
          : `/api/compliance-rules/${r.check!.id}/`,
        { method: "PATCH", body: JSON.stringify({ enabled: true }) }
      ),
    onSuccess: (_d, r) => {
      const stays =
        !r.tag || !r.check
          ? null
          : !canDo("tag", "change")
            ? "Only the check. You don't have the right to change tags."
            : !canDo("compliancerule", "change")
              ? "Only the tag. You don't have the right to change compliance rules."
              : null
      toast.success(`${r.name} is on`, stays ? { description: stays } : {})
      invalidateRules(qc)
    },
    onError: (err) => apiErrorToast(err),
  })
  return m.mutate
}
