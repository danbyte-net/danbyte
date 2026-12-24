import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"

import type {
  ComplianceConnectionResult,
  ComplianceOffender,
  CompliancePackRule,
  ComplianceRule,
  ComplianceRuleResult,
  ComplianceSeverity,
  ComplianceViolation,
} from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { InfoTip } from "@/components/ui/info-tip"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { TimeCell } from "@/components/cells/time-ago"
import { useDateFormat } from "@/lib/datetime"
import {
  CONFIG_DRIFT_RULE_ID,
  OBJ_ROUTE,
  SEV_VARIANT,
  SEVERITY_RANK,
  SeverityBadge,
  TriageBadge,
  ViolationDetail,
  countByType,
  countOf,
  ruleSummary,
} from "@/components/compliance/compliance-shared"
import { PersonLink } from "@/components/user-avatar"

const sevSort = (s: ComplianceSeverity) => SEVERITY_RANK[s]

/** The object's name, linked to its page. */
export function ObjectLink({
  objectType,
  id,
  label,
}: {
  objectType: string
  id: string
  label: string
}) {
  const route = OBJ_ROUTE[objectType]
  return route ? (
    <Link to={route} params={{ id }} className="link font-mono font-medium">
      {label}
    </Link>
  ) : (
    <span className="font-mono font-medium">{label}</span>
  )
}

/** A rule's name, linked to its page - config drift to the drift page. */
export function RuleLink({
  id,
  name,
  muted,
}: {
  id: string
  name: string
  muted?: boolean
}) {
  const cls = muted
    ? "link text-muted-foreground hover:text-foreground"
    : "link font-medium"
  return id === CONFIG_DRIFT_RULE_ID ? (
    <Link to="/config-drift" className={cls}>
      {name}
    </Link>
  ) : (
    <Link to="/compliance-rules/$id" params={{ id }} className={cls}>
      {name}
    </Link>
  )
}

/** Whether a rule has open failures: only then does its severity count. */
export function isFailing(
  r: Pick<ComplianceRuleResult, "open" | "violations"> | undefined
): boolean {
  return !!r && (r.open ?? r.violations) > 0
}

/** The rule's current result: an OK badge, or its open failures counted in
 * its object type and tinted by its severity, linked to the Violations tab
 * filtered to it. Triaged failures follow, muted. `part` draws the badge or
 * the words after it alone, for a card that sets them apart. */
export function RuleResult({
  rule,
  enabled = true,
  part,
}: {
  part?: "badge" | "note"
  rule?: Pick<
    ComplianceRuleResult,
    | "id"
    | "severity"
    | "object_type"
    | "violations"
    | "open"
    | "acknowledged"
    | "snoozed"
    | "object_types"
    | "by_type"
    | "error"
    | "not_checked"
    | "judged"
    | "unknown"
    | "asks_hosts"
  >
  enabled?: boolean
}) {
  const badge = part !== "note"
  const note = part !== "badge"
  if (!enabled) return badge && <Badge variant="outline">Disabled</Badge>
  if (!rule) return badge && <span className="text-muted-foreground">-</span>
  // A rule that could not be judged never reads as passing.
  if (rule.error) return badge && <Badge variant="destructive">Broken</Badge>
  if (rule.not_checked)
    return !note ? (
      <Badge variant="outline">Not checked</Badge>
    ) : badge ? (
      <NotChecked reason={rule.not_checked} />
    ) : (
      <span className="block truncate text-xs text-muted-foreground">
        {rule.not_checked}
      </span>
    )
  const short = rule.judged != null && (
    <span className="text-xs whitespace-nowrap text-muted-foreground">
      First {rule.judged.toLocaleString()} checked
    </span>
  )
  // Too little is documented to say: neither OK nor a failure.
  const unknown = !!rule.unknown && (
    <Link
      to="/compliance-rules/$id"
      params={{ id: rule.id }}
      search={{ tab: "results", state: "unknown" } as never}
      className="rounded-[5px] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
    >
      <Badge variant="outline">
        {rule.unknown.toLocaleString()}{" "}
        {rule.asks_hosts ? "not checked" : "unknown"}
      </Badge>
    </Link>
  )
  if (rule.violations === 0) {
    if (unknown) return badge && unknown
    if (short) return note && short
    return badge && <Badge variant="success">OK</Badge>
  }
  const open = rule.open ?? rule.violations
  const triaged = rule.violations - open
  const multi = (rule.object_types?.length ?? 1) > 1
  // Several types: per type while nothing is triaged, else the open total.
  const label = !multi
    ? countOf(rule.object_type, open)
    : triaged === 0 && rule.by_type
      ? countByType(rule.by_type)
      : `${open.toLocaleString()} ${open === 1 ? "object" : "objects"}`
  return (
    <span className="inline-flex items-center gap-2">
      {!badge ? null : open > 0 ? (
        <Link
          to="/compliance"
          search={{ tab: "violations", rule: rule.id, state: "open" }}
          className="rounded-[5px] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <Badge variant={SEV_VARIANT[rule.severity]}>{label}</Badge>
        </Link>
      ) : (
        <Badge variant="secondary">All triaged</Badge>
      )}
      {note && triaged > 0 && (
        <Link
          to="/compliance"
          search={{
            tab: "violations",
            rule: rule.id,
            state: "acknowledged,snoozed",
          }}
          className="link text-xs text-muted-foreground"
        >
          {triaged.toLocaleString()} triaged
        </Link>
      )}
      {note && unknown}
      {note && short}
    </span>
  )
}

/** A rule with nothing to judge on: neither passed nor failed. */
export function NotChecked({ reason }: { reason: string }) {
  return (
    <span className="inline-flex max-w-full min-w-0 items-center gap-2">
      <Badge variant="outline">Not checked</Badge>
      <span className="truncate text-xs text-muted-foreground">{reason}</span>
    </span>
  )
}

// ─── Rule packs ──────────────────────────────────────────────────────────────

/** A pack's rules: ticked to add, with what each would fail here. */
export function packRuleColumns({
  picked,
  canPick,
  pickable,
  onPick,
  onChoose,
}: {
  picked: Set<string>
  canPick: (r: CompliancePackRule) => boolean
  pickable: CompliancePackRule[]
  onPick: (next: Set<string>) => void
  /** Opens "What is what" for a rule that needs to know the user's roles. */
  onChoose?: (r: CompliancePackRule) => void
}): ColumnDef<CompliancePackRule>[] {
  const all = pickable.length > 0 && pickable.every((r) => picked.has(r.key))
  return [
    {
      id: "pick",
      enableSorting: false,
      header: () =>
        pickable.length > 0 && (
          <Checkbox
            checked={all}
            aria-label="Select all rules"
            onCheckedChange={() =>
              onPick(new Set(all ? [] : pickable.map((r) => r.key)))
            }
          />
        ),
      cell: ({ row: { original: r } }) => (
        <Checkbox
          checked={r.state === "added" || picked.has(r.key)}
          disabled={!canPick(r)}
          aria-label={r.name}
          onCheckedChange={(on) => {
            const next = new Set(picked)
            if (on) next.add(r.key)
            else next.delete(r.key)
            onPick(next)
          }}
        />
      ),
    },
    {
      id: "rule",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Rule" />,
      cell: ({ row: { original: r } }) => (
        <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
          {r.rule_id ? (
            <RuleLink id={r.rule_id} name={r.name} />
          ) : (
            <span className="font-medium">{r.name}</span>
          )}
          {r.description && <InfoTip>{r.description}</InfoTip>}
        </span>
      ),
    },
    {
      id: "severity",
      accessorFn: (r) => sevSort(r.severity),
      header: ({ column }) => <SortHeader column={column} label="Severity" />,
      cell: ({ row }) => <SeverityBadge severity={row.original.severity} />,
    },
    {
      id: "result",
      accessorFn: (r) => r.failing ?? -1,
      header: ({ column }) => <SortHeader column={column} label="Would fail" />,
      cell: ({ row }) => (
        <PackRuleResult rule={row.original} onChoose={onChoose} />
      ),
    },
  ]
}

function PackRuleResult({
  rule: r,
  onChoose,
}: {
  rule: CompliancePackRule
  onChoose?: (r: CompliancePackRule) => void
}) {
  const muted = "text-xs text-muted-foreground"
  if (r.state === "added") {
    if (!r.update) return <span className={muted}>Added</span>
    const parts = [
      r.update.take.length && `Changes ${r.update.take.join(", ")}`,
      r.update.keep.length && `Keeps your ${r.update.keep.join(", ")}`,
    ].filter(Boolean)
    return (
      <span className="inline-flex items-center gap-2">
        <Badge variant="secondary">Update</Badge>
        <span className={`${muted} whitespace-normal`}>
          {parts.join(" · ")}
        </span>
      </span>
    )
  }
  if (r.error && onChoose && r.places?.length)
    return (
      <span className="inline-flex items-center gap-2">
        <Button size="xs" variant="outline" onClick={() => onChoose(r)}>
          Choose roles
        </Button>
        {!r.needs?.length && <span className={muted}>{r.error}</span>}
      </span>
    )
  if (r.error)
    return (
      <span className="inline-flex items-center gap-2">
        <Badge variant="outline">Not available</Badge>
        <span className={muted}>{r.error}</span>
      </span>
    )
  if (r.not_checked) return <NotChecked reason={r.not_checked} />
  const failing = r.failing ?? 0
  const scope = r.in_scope ?? 0
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <span
        className={failing ? "num font-medium" : "num text-muted-foreground"}
      >
        {failing.toLocaleString()}
      </span>
      <span className={muted}>
        of{" "}
        {r.object_types.length === 1
          ? countOf(r.object_types[0], scope)
          : `${scope.toLocaleString()} objects`}
      </span>
      {!!r.unknown && (
        <span className={muted}>· {r.unknown.toLocaleString()} unknown</span>
      )}
      {r.state === "removed" && <span className={muted}>· Deleted before</span>}
    </span>
  )
}

/** The day a triage decision ends. */
function EndDate({ iso }: { iso: string }) {
  const { formatDate } = useDateFormat()
  return <>{formatDate(iso)}</>
}

// ─── Violations ──────────────────────────────────────────────────────────────

/** One violation: a rule failing an object. `select` adds the checkbox
 * column the triage bar works from. */
export function violationColumns<
  T extends ComplianceViolation = ComplianceViolation,
>({
  select,
}: {
  select?: boolean
} = {}): ColumnDef<T>[] {
  const cols: ColumnDef<T>[] = [
    {
      id: "severity",
      accessorFn: (v) => sevSort(v.severity),
      header: ({ column }) => <SortHeader column={column} label="Severity" />,
      cell: ({ row }) => <SeverityBadge severity={row.original.severity} />,
    },
    {
      id: "object",
      accessorKey: "object_repr",
      header: ({ column }) => <SortHeader column={column} label="Object" />,
      cell: ({ row }) => {
        const v = row.original
        const name = (
          <ObjectLink
            objectType={v.object_type}
            id={v.object_id}
            label={v.object_repr}
          />
        )
        return v.detail || v.link ? (
          <span className="whitespace-nowrap">
            {name}
            <ViolationDetail
              detail={v.detail}
              link={v.link}
              className="ml-2 text-xs text-muted-foreground"
            />
          </span>
        ) : (
          name
        )
      },
    },
    {
      id: "type",
      accessorKey: "object_type_label",
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) => (
        <span className="text-xs text-muted-foreground">
          {row.original.object_type_label}
        </span>
      ),
    },
    {
      id: "rule",
      accessorKey: "rule_name",
      header: ({ column }) => <SortHeader column={column} label="Rule" />,
      cell: ({ row }) => (
        <RuleLink
          id={row.original.rule_id}
          name={row.original.rule_name}
          muted
        />
      ),
    },
    {
      id: "site",
      accessorFn: (v) => v.site_name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Site" />,
      cell: ({ row }) =>
        row.original.site_id ? (
          <Link
            to="/sites/$id"
            params={{ id: row.original.site_id }}
            className="link text-muted-foreground hover:text-foreground"
          >
            {row.original.site_name}
          </Link>
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "state",
      accessorFn: (v) => v.state ?? "open",
      header: ({ column }) => <SortHeader column={column} label="State" />,
      cell: ({ row }) => {
        const v = row.original
        return (
          <span className="inline-flex items-center gap-2">
            <TriageBadge state={v.state} showOpen />
            {v.state === "snoozed" && v.snoozed_until ? (
              <span className="text-xs text-muted-foreground">
                until <EndDate iso={v.snoozed_until} />
              </span>
            ) : v.state === "acknowledged" && v.acknowledged_at ? (
              <span className="text-xs text-muted-foreground">
                <PersonLink
                  name={v.acknowledged_by ?? ""}
                  username={v.acknowledged_by}
                />{" "}
                · <TimeCell iso={v.acknowledged_at} />
                {v.acknowledged_until && (
                  <>
                    {" "}
                    · until <EndDate iso={v.acknowledged_until} />
                  </>
                )}
              </span>
            ) : null}
          </span>
        )
      },
    },
    {
      id: "note",
      accessorFn: (v) => v.note ?? "",
      header: "Note",
      cell: ({ row }) => (
        <span className="text-xs text-muted-foreground">
          {row.original.note || ""}
        </span>
      ),
    },
  ]
  return select ? [selectionColumn<T>(), ...cols] : cols
}

// ─── Top offenders ───────────────────────────────────────────────────────────

export function offenderColumns(): ColumnDef<ComplianceOffender>[] {
  return [
    {
      id: "object",
      accessorKey: "object_repr",
      header: ({ column }) => <SortHeader column={column} label="Object" />,
      cell: ({ row }) => (
        <ObjectLink
          objectType={row.original.object_type}
          id={row.original.object_id}
          label={row.original.object_repr}
        />
      ),
    },
    {
      id: "type",
      accessorKey: "object_type_label",
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) => (
        <span className="text-xs text-muted-foreground">
          {row.original.object_type_label}
        </span>
      ),
    },
    {
      id: "site",
      accessorKey: "site_name",
      header: ({ column }) => <SortHeader column={column} label="Site" />,
      cell: ({ row }) => (
        <span className="text-muted-foreground">
          {row.original.site_name || "-"}
        </span>
      ),
    },
    {
      id: "worst",
      accessorFn: (o) => sevSort(o.worst_severity),
      header: ({ column }) => <SortHeader column={column} label="Worst" />,
      cell: ({ row }) => (
        <SeverityBadge severity={row.original.worst_severity} />
      ),
    },
    {
      id: "rules",
      accessorFn: (o) => o.rules.join(", "),
      header: "Rules",
      cell: ({ row }) => (
        <span className="text-xs text-muted-foreground">
          {row.original.rules.join(", ")}
        </span>
      ),
    },
    {
      id: "violations",
      accessorKey: "violations",
      header: ({ column }) => <SortHeader column={column} label="Violations" />,
      cell: ({ row }) => (
        <Link
          to="/compliance"
          search={{ tab: "violations", device: row.original.object_id }}
          className="num link font-medium"
        >
          {row.original.violations}
        </Link>
      ),
    },
  ]
}

// ─── Rules ───────────────────────────────────────────────────────────────────

/** The Rules tab: each rule with its condition, severity and live result. */
export function ruleColumns({
  results,
}: {
  results: Map<string, ComplianceRuleResult>
}): ColumnDef<ComplianceRule>[] {
  return [
    {
      id: "rule",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Rule" />,
      cell: ({ row }) => (
        <RuleLink id={row.original.id} name={row.original.name} />
      ),
    },
    {
      id: "severity",
      accessorFn: (r) => sevSort(r.severity),
      header: ({ column }) => <SortHeader column={column} label="Severity" />,
      cell: ({ row }) => (
        <SeverityBadge
          severity={row.original.severity}
          quiet={!isFailing(results.get(row.original.id))}
        />
      ),
    },
    {
      id: "result",
      accessorFn: (r) => {
        const res = results.get(r.id)
        if (!r.enabled || !res) return -1
        return (
          (res.open ?? res.violations) * 10 +
          (res.violations > 0 ? sevSort(r.severity) : 0)
        )
      },
      header: ({ column }) => <SortHeader column={column} label="Result" />,
      cell: ({ row }) => (
        <RuleResult
          rule={results.get(row.original.id)}
          enabled={row.original.enabled}
        />
      ),
    },
    {
      id: "applies",
      accessorKey: "object_type_label",
      header: ({ column }) => <SortHeader column={column} label="Applies to" />,
      cell: ({ row }) => (
        <span className="text-muted-foreground">
          {row.original.object_type_label}
        </span>
      ),
    },
    {
      id: "check",
      accessorFn: (r) => ruleSummary(r),
      header: "Check",
      cell: ({ row }) => (
        <span className="text-[12px] text-muted-foreground">
          {ruleSummary(row.original)}
        </span>
      ),
    },
  ]
}

// ─── Connection results ──────────────────────────────────────────────────────

/** What a connection rule found, one row per object of one state. */
export function connectionResultColumns(): ColumnDef<ComplianceConnectionResult>[] {
  return [
    {
      id: "object",
      accessorKey: "object_repr",
      header: "Object",
      cell: ({ row: { original: r } }) => (
        <ObjectLink
          objectType={r.object_type}
          id={r.object_id}
          label={r.object_repr}
        />
      ),
    },
    {
      id: "result",
      accessorKey: "detail",
      header: "Result",
      cell: ({ row: { original: r } }) => (
        <ViolationDetail
          detail={r.detail}
          link={r.link}
          className="text-muted-foreground"
        />
      ),
    },
    {
      id: "site",
      accessorKey: "site_name",
      header: "Site",
      cell: ({ row: { original: r } }) => (
        <span className="text-muted-foreground">{r.site_name || "-"}</span>
      ),
    },
  ]
}
