import type { ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { Copy } from "lucide-react"

import {
  configMarks,
  marksByLine,
} from "@/components/compliance/use-config-marks"
import type { ConfigOwner } from "@/components/compliance/use-config-marks"
import { api } from "@/lib/api"
import type { ConfigFound, ConfigLine } from "@/lib/api"
import { copyWithToast } from "@/lib/clipboard"
import { TimeCell } from "@/components/cells/time-ago"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

/** Where a configuration was read. */
const SOURCE: Record<string, string> = {
  oxidized: "Oxidized",
  report: "Runner",
  stored: "Stored configuration",
}

/** "Oxidized, 2 hours ago"; nothing when none was found. */
export function ConfigSource({
  source,
  at,
}: {
  source: string
  at: string | null
}) {
  if (!source || !at) return null
  return (
    <span className="whitespace-nowrap">
      {SOURCE[source] ?? source}, <TimeCell iso={at} />
    </span>
  )
}

/** One result, never green for what nobody knows. */
export function ConfigState({ state }: { state: ConfigFound["state"] }) {
  return state === "failed" ? (
    <Badge variant="destructive">Failed</Badge>
  ) : state === "passed" ? (
    <Badge variant="success">Passed</Badge>
  ) : (
    <Badge variant="outline">Not known</Badge>
  )
}

/** Lines as a configuration has them, each parent once above its own. */
export function asConfig(lines: ConfigLine[]): { text: string; n?: number }[] {
  const out: { text: string; n?: number }[] = []
  let above: string[] = []
  for (const line of lines) {
    let same = 0
    while (same < line.in.length && above[same] === line.in[same]) same++
    // Two on one level: nothing between them has to be written again.
    line.in
      .slice(same)
      .forEach((parent, i) => out.push({ text: " ".repeat(same + i) + parent }))
    out.push({ text: " ".repeat(line.in.length) + line.line, n: line.n })
    above = [...line.in, line.line]
  }
  return out
}

/** To the Config tab of a device or VM, at a line when there is one. */
function ToConfig({
  of,
  line,
  children,
}: {
  of: { type: ConfigOwner; id: string }
  line?: number
  children: ReactNode
}) {
  return (
    <Link
      to={of.type === "device" ? "/devices/$id" : "/virtual-machines/$id"}
      params={{ id: of.id }}
      search={{ tab: "config", line }}
      className="link"
    >
      {children}
    </Link>
  )
}

function Lines({
  title,
  lines,
  count,
  action,
  of,
  must,
}: {
  /** `{line number: what that line must be}`. */
  must?: Map<number, string>
  /** Whose configuration it is, to link the numbers to it. */
  of?: { type: ConfigOwner; id: string }
  title: string
  lines: ConfigLine[]
  count: number
  action?: ReactNode
}) {
  if (!lines.length) return null
  const rows = asConfig(lines)
  const numbered = rows.some((r) => r.n !== undefined)
  return (
    <div>
      <div className="flex min-h-7 items-center gap-2">
        <h4 className="text-xs font-medium whitespace-nowrap">{title}</h4>
        <span className="num text-xs text-muted-foreground">
          {count.toLocaleString()}
        </span>
        {action}
      </div>
      <ul className="overflow-x-auto font-mono text-xs leading-5">
        {rows.map((r, i) => (
          <li key={i} className="flex whitespace-pre">
            {numbered && (
              <span className="mr-3 w-10 shrink-0 text-right text-muted-foreground select-none">
                {of && r.n ? (
                  <ToConfig of={of} line={r.n}>
                    {r.n}
                  </ToConfig>
                ) : (
                  r.n
                )}
              </span>
            )}
            <span>{r.text}</span>
            {r.n !== undefined && must?.has(r.n) && (
              <span className="ml-6 text-muted-foreground">
                <span className="font-sans">Must be</span> {must.get(r.n)}
              </span>
            )}
          </li>
        ))}
      </ul>
      {count > lines.length && (
        <p className="text-xs text-muted-foreground">
          and {(count - lines.length).toLocaleString()} more
        </p>
      )}
    </div>
  )
}

/** The lines a rule found on one device. */
export function FoundLines({
  found: f,
  patterns,
  of,
}: {
  found: ConfigFound
  /** Whose lines they are; their numbers link to its configuration then. */
  of?: { type: ConfigOwner; id: string }
  /** What is missing is a pattern then, and no use to copy. */
  patterns?: boolean
}) {
  const copy = () =>
    void copyWithToast(
      asConfig(f.missing)
        .map((r) => r.text)
        .join("\n") + "\n",
      "Copied"
    )
  // A missing line that is there with another value. One that isn't allowed
  // either stands in that list.
  const must = new Map<number, string>()
  const other: ConfigLine[] = []
  for (const { now, n, ...line } of f.missing) {
    if (now === undefined || n === undefined) continue
    if (!must.has(n) && !f.extra.some((e) => e.n === n))
      other.push({ in: line.in, line: now, n })
    must.set(n, line.line)
  }
  const missing = f.missing.map((l) => ({ in: l.in, line: l.line }))
  return (
    <div className="space-y-3 empty:hidden">
      <Lines
        title="Missing"
        lines={missing}
        count={f.missing_count}
        action={
          !patterns && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="h-7 text-muted-foreground"
              onClick={copy}
            >
              <Copy className="h-3.5 w-3.5" />
              {f.missing_count > f.missing.length
                ? `Copy these ${f.missing.length} lines`
                : "Copy missing lines"}
            </Button>
          )
        }
      />
      <Lines
        title="Another value"
        lines={other}
        count={other.length}
        of={of}
        must={must}
      />
      <Lines
        title="Not allowed"
        lines={f.extra}
        count={f.extra_count}
        of={of}
        must={must}
      />
      <Lines
        title="Found"
        lines={f.present ?? []}
        count={f.present_count ?? 0}
      />
    </div>
  )
}

/** A failed configuration rule on the device's compliance page. */
export function ConfigRuleLines({
  ruleId,
  type,
  id,
  patterns,
}: {
  ruleId: string
  patterns?: boolean
  type: ConfigOwner
  id: string
}) {
  const q = useQuery({
    queryKey: ["compliance-config-lines", ruleId, type, id],
    queryFn: () =>
      api<ConfigFound>(
        `/api/compliance-rules/${ruleId}/config-lines/?object_type=${type}&object_id=${id}`
      ),
    refetchOnWindowFocus: false,
  })
  const marks = useQuery(configMarks(type, id))
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />
  // The first line of the rule there: not allowed, or missing something.
  const rule = marks.data?.rules.find((r) => r.id === ruleId)
  const first = rule && marksByLine([rule]).keys().next().value
  return (
    <div className="space-y-2">
      <p className="flex items-center gap-3 text-xs text-muted-foreground">
        <ConfigSource source={q.data.source} at={q.data.config_at} />
        {q.data.source && (
          <ToConfig of={{ type, id }} line={first}>
            Show in configuration
          </ToConfig>
        )}
      </p>
      <FoundLines found={q.data} patterns={patterns} of={{ type, id }} />
    </div>
  )
}
