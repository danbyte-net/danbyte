import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"
import { Power } from "lucide-react"

import type { ComplianceRuleResult, Tag, TagRule } from "@/lib/api"
import { versionText } from "@/lib/filter-expr"
import { TagBadge } from "@/components/cells/tag-badge"
import { TimeCell } from "@/components/cells/time-ago"
import { isFailing } from "@/components/columns/compliance-columns"
import {
  CONNECTION_CHECKS,
  SEVERITY_LABEL,
  SEVERITY_RANK,
  SeverityBadge,
  countOf,
  typesLabel,
} from "@/components/compliance/compliance-shared"
import { SortHeader } from "@/components/data-table"
import { RowActions } from "@/components/row-actions"
import { isOn, looksFor } from "@/components/rules/rules"
import type { RuleResults, RuleRow } from "@/components/rules/rules"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

const Muted = ({ children }: { children: React.ReactNode }) => (
  <span className="text-[12px] whitespace-nowrap text-muted-foreground">
    {children}
  </span>
)

/** A word and what follows it, kept together. */
function Part({
  word,
  off,
  children,
}: {
  word?: string
  off?: boolean
  children: React.ReactNode
}) {
  return (
    <span className={cn("inline-flex items-center gap-1", off && "opacity-60")}>
      {word && <Muted>{word}</Muted>}
      {children}
      {off && <Muted>off</Muted>}
    </span>
  )
}

const Tags = ({ tags }: { tags: Tag[] }) => (
  <>
    {tags.map((t) => (
      <TagBadge key={t.id} tag={t} byRule />
    ))}
  </>
)

/** The tags a rule sets, each step with its versions. */
export function TagRuleSteps({ rule }: { rule: Pick<TagRule, "steps"> }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <StepParts rule={rule} />
    </div>
  )
}

function StepParts({
  rule,
  word,
  off,
}: {
  rule: Pick<TagRule, "steps">
  word?: string
  off?: boolean
}) {
  return rule.steps.map((s) => (
    <Part key={s.id} word={s.version ? versionText(s.version) : word} off={off}>
      <Tags tags={s.tags} />
    </Part>
  ))
}

/** What follows when a rule hits: its tags, and what it counts as. */
function Then({
  row: { tag, check },
  results,
}: {
  row: RuleRow
  results: RuleResults
}) {
  const on = !!(tag?.enabled || check?.enabled)
  // Only one of the two is on: say which isn't.
  const off = (x?: { enabled: boolean }) => on && !x?.enabled
  return (
    <div className="flex w-max max-w-96 flex-wrap items-center gap-x-3 gap-y-1">
      {tag && <StepParts rule={tag} word="Adds" off={off(tag)} />}
      {check && (
        <Part word="Fails as" off={off(check)}>
          <Link
            to="/compliance-rules/$id"
            params={{ id: check.id }}
            aria-label={`${check.name}: ${SEVERITY_LABEL[check.severity]}`}
            className="rounded-[5px] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            <SeverityBadge
              severity={check.severity}
              quiet={!isFailing(results.checks.get(check.id))}
            />
          </Link>
        </Part>
      )}
      {!!check?.fail_tags?.length && (
        <Part word="Adds" off={off(check)}>
          <Tags tags={check.fail_tags} />
        </Part>
      )}
      {!!check?.pass_tags?.length && (
        <Part word="If it passes, adds" off={off(check)}>
          <Tags tags={check.pass_tags} />
        </Part>
      )}
    </div>
  )
}

function thenText({ tag, check }: RuleRow): string {
  const names = (tags?: Tag[]) => (tags ?? []).map((t) => t.name).join(", ")
  return [
    ...(tag?.steps ?? []).map(
      (s) => `${s.version ? versionText(s.version) : "Adds"} ${names(s.tags)}`
    ),
    check && `Fails as ${SEVERITY_LABEL[check.severity]}`,
    check?.fail_tags?.length && `Adds ${names(check.fail_tags)}`,
    check?.pass_tags?.length && `If it passes, adds ${names(check.pass_tags)}`,
  ]
    .filter(Boolean)
    .join("; ")
}

const n = (count: number, one: string) =>
  `${count.toLocaleString()} ${one}${count === 1 ? "" : "s"}`

/** "2 devices fail", "4 hosts fail" for devices and virtual machines together. */
function failsText(r: ComplianceRuleResult): string {
  const count = r.open ?? r.violations
  const types = r.object_types ?? [r.object_type]
  const what =
    types.length === 1
      ? countOf(types[0], count)
      : n(
          count,
          types.every((t) => t === "device" || t === "virtualmachine")
            ? "host"
            : "object"
        )
  return `${what} ${count === 1 ? "fails" : "fail"}`
}

interface Result {
  /** null: nothing to say, it is off or not known yet. */
  count: number | null
  text: string
  /** Hosts nobody can tell of. */
  unsure: number
  /** Why there is no number. */
  why?: string
  badge?: "Broken" | "Not checked"
}

/** One number for a line: the hosts that have the tag, or what fails the check. A line
 * that has both is about the same hosts. */
export function resultOf(r: RuleRow, results: RuleResults): Result {
  if (r.tag?.enabled)
    return {
      count: r.tag.hosts,
      text: n(r.tag.hosts, "host"),
      unsure: results.notChecked[r.tag.id] ?? 0,
    }
  const none: Result = { count: null, text: "-", unsure: 0 }
  const found = r.check?.enabled && results.checks.get(r.check.id)
  if (!found) return none
  if (found.error)
    return { ...none, text: "Broken", badge: "Broken", why: found.error }
  if (found.not_checked)
    return {
      ...none,
      text: "Not checked",
      badge: "Not checked",
      why: found.not_checked,
    }
  return {
    count: found.open ?? found.violations,
    text: failsText(found),
    unsure: found.unknown ?? 0,
  }
}

function ResultCell({ row, results }: { row: RuleRow; results: RuleResults }) {
  const res = resultOf(row, results)
  const found = row.check && results.checks.get(row.check.id)
  const tag = row.tag?.enabled ? row.tag : undefined
  if (!isOn(row)) return <Muted>-</Muted>
  if (res.badge)
    return (
      <div>
        <Badge variant={res.badge === "Broken" ? "destructive" : "outline"}>
          {res.badge}
        </Badge>
        <span className="block max-w-64 truncate text-[12px] text-muted-foreground">
          {res.why}
        </span>
      </div>
    )
  if (res.count === null)
    return <Muted>{results.failed ? "Not known" : "Counting…"}</Muted>
  const quiet = res.count === 0 ? "text-muted-foreground" : ""
  const triaged = tag || !found ? 0 : found.violations - (found.open ?? 0)
  return (
    <div className="whitespace-nowrap">
      {tag ? (
        <Link
          to="/tag-rules/$id"
          params={{ id: tag.id }}
          search={{ tab: "hosts" } as never}
          className={cn("link num", quiet)}
        >
          {res.text}
        </Link>
      ) : (
        <Link
          to="/compliance"
          search={{ tab: "violations", rule: row.check!.id, state: "open" }}
          className={cn("link num", quiet)}
        >
          {res.text}
        </Link>
      )}
      {(res.unsure > 0 || triaged > 0) && (
        <span className="num block text-[12px] text-muted-foreground">
          {triaged > 0 && `${triaged.toLocaleString()} triaged`}
          {triaged > 0 && res.unsure > 0 && " · "}
          {res.unsure > 0 &&
            (tag ? (
              <Link
                to="/tag-rules/$id"
                params={{ id: tag.id }}
                search={{ tab: "hosts", state: "not_checked" } as never}
                className="link text-muted-foreground"
              >
                {res.unsure.toLocaleString()} not checked
              </Link>
            ) : (
              <Link
                to="/compliance-rules/$id"
                params={{ id: row.check!.id }}
                search={{ tab: "results", state: "unknown" } as never}
                className="link text-muted-foreground"
              >
                {res.unsure.toLocaleString()} not checked
              </Link>
            ))}
        </span>
      )}
    </div>
  )
}

/** A tag rule's state in one badge: off, standing still, or fine. */
export function TagRuleState({
  rule,
}: {
  rule: Pick<TagRule, "enabled" | "error" | "checked_at">
}) {
  if (!rule.enabled) return <Badge variant="outline">Off</Badge>
  if (rule.error)
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <Badge variant="destructive" tabIndex={0}>
            Stopped
          </Badge>
        </TooltipTrigger>
        <TooltipContent>{rule.error}</TooltipContent>
      </Tooltip>
    )
  if (!rule.checked_at) return <Badge variant="outline">Checking…</Badge>
  return <Badge variant="success">On</Badge>
}

const stateText = (r: RuleRow): string =>
  !isOn(r)
    ? "Off"
    : r.tag?.enabled && r.tag.error
      ? "Stopped"
      : r.tag?.enabled && !r.tag.checked_at
        ? "Checking"
        : "On"

export interface RuleActions {
  mayTag: boolean
  mayCheck: boolean
  mayDeleteCheck: boolean
  onSwitch: (r: RuleRow, on: boolean) => void
  onDelete: (r: RuleRow) => void
}

/** The list of rules: what each looks for, what it finds now, and what follows. */
export function ruleListColumns({
  results,
  mayTag,
  mayCheck,
  mayDeleteCheck,
  onSwitch,
  onDelete,
}: { results: RuleResults } & RuleActions): ColumnDef<RuleRow>[] {
  return [
    {
      id: "rule",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Rule" />,
      cell: ({ row: { original: r } }) => (
        // Takes the width that is left and cuts its text, never pushes State out.
        <div className="min-w-64">
          <div className="w-0 min-w-full">
            <Link
              to={r.tag ? "/tag-rules/$id" : "/compliance-rules/$id"}
              params={{ id: r.id }}
              className="link block truncate font-medium"
            >
              {r.name}
            </Link>
            <span className="block truncate text-[12px] text-muted-foreground">
              {r.line.word && (
                <span className="text-foreground">{r.line.word} </span>
              )}
              {r.line.text}
            </span>
          </div>
        </div>
      ),
    },
    {
      id: "result",
      accessorFn: (r) => resultOf(r, results).count ?? -1,
      header: ({ column }) => <SortHeader column={column} label="Result now" />,
      meta: {
        label: "Result now",
        export: {
          header: "Result now",
          value: (r: RuleRow) => {
            const res = resultOf(r, results)
            return res.unsure
              ? `${res.text}, ${res.unsure} not checked`
              : res.text
          },
        },
      },
      cell: ({ row }) => <ResultCell row={row.original} results={results} />,
    },
    {
      id: "then",
      accessorFn: thenText,
      header: "Then",
      cell: ({ row }) => <Then row={row.original} results={results} />,
    },
    {
      id: "state",
      accessorFn: stateText,
      header: ({ column }) => <SortHeader column={column} label="State" />,
      cell: ({ row: { original: r } }) =>
        r.tag?.enabled ? (
          <TagRuleState rule={r.tag} />
        ) : isOn(r) ? (
          <Badge variant="success">On</Badge>
        ) : (
          <Badge variant="outline">Off</Badge>
        ),
    },
    {
      id: "severity",
      accessorFn: (r) => (r.check ? SEVERITY_RANK[r.check.severity] : 0),
      header: ({ column }) => <SortHeader column={column} label="Severity" />,
      meta: {
        label: "Severity",
        defaultHidden: true,
        export: {
          header: "Severity",
          value: (r: RuleRow) =>
            r.check ? SEVERITY_LABEL[r.check.severity] : "",
        },
      },
      cell: ({ row: { original: r } }) =>
        r.check ? (
          <SeverityBadge
            severity={r.check.severity}
            quiet={!isFailing(results.checks.get(r.check.id))}
          />
        ) : (
          <Muted>-</Muted>
        ),
    },
    {
      id: "applies",
      accessorFn: (r) => typesLabel((r.tag ?? r.check)!.object_types),
      header: ({ column }) => <SortHeader column={column} label="Applies to" />,
      meta: { label: "Applies to", defaultHidden: true },
      cell: ({ getValue }) => <Muted>{getValue<string>()}</Muted>,
    },
    {
      id: "looks_for",
      accessorFn: looksFor,
      header: "Looks for",
      meta: { label: "Looks for", defaultHidden: true },
      cell: ({ getValue }) => <Muted>{getValue<string>()}</Muted>,
    },
    {
      id: "checked",
      // A check only keeps a time where a background run judges it.
      accessorFn: (r) =>
        r.tag
          ? r.tag.checked_at
          : r.check && CONNECTION_CHECKS.has(r.check.check_type)
            ? r.check.checked_at
            : null,
      header: ({ column }) => (
        <SortHeader column={column} label="Last checked" />
      ),
      meta: { label: "Last checked", defaultHidden: true },
      cell: ({ getValue }) => {
        const at = getValue<string | null | undefined>()
        return at ? <TimeCell iso={at} /> : <Muted>-</Muted>
      },
    },
    {
      id: "description",
      accessorFn: (r) => (r.tag ?? r.check)?.description ?? "",
      header: "Description",
      meta: { label: "Description", defaultHidden: true },
      cell: ({ getValue }) => <Muted>{getValue<string>()}</Muted>,
    },
    {
      id: "actions",
      enableHiding: false,
      enableSorting: false,
      cell: ({ row: { original: r } }) => {
        // Of what this person may change: the other half of a line may be on.
        const verb =
          (r.tag?.enabled && mayTag) || (r.check?.enabled && mayCheck)
            ? "Turn off"
            : "Turn on"
        return (
          <RowActions
            extra={
              ((r.tag && mayTag) || (r.check && mayCheck)) && (
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-7 w-7 text-muted-foreground hover:text-foreground"
                  title={verb}
                  onClick={() => onSwitch(r, verb === "Turn on")}
                >
                  <Power className="h-3.5 w-3.5" />
                  <span className="sr-only">{verb}</span>
                </Button>
              )
            }
            {...(r.tag && mayTag
              ? {
                  editTo: "/tag-rules/$id/edit" as const,
                  editParams: { id: r.tag.id },
                }
              : r.check && mayCheck
                ? {
                    editTo: "/compliance-rules/$id/edit" as const,
                    editParams: { id: r.check.id },
                  }
                : {})}
            onDelete={
              (r.tag && mayTag) || (r.check && mayDeleteCheck)
                ? () => onDelete(r)
                : undefined
            }
          />
        )
      },
    },
  ]
}
