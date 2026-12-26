import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"

import { useReturnTo } from "@/lib/return-to"
import { useQuery } from "@tanstack/react-query"
import { ChevronLeft, ChevronRight } from "lucide-react"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { ChangeLogEntry } from "@/lib/api"
import { VIA_LABEL } from "@/lib/audit-source"
import { changeLogRoute, objectListRoute } from "@/lib/object-routes"
import { ACTION_VARIANT, diffEntries } from "@/components/audit/entry-changes"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { KvCard, mono, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { QueryError } from "@/components/query-error"
import { usePageTitle } from "@/lib/page-title"
import { useDateFormat } from "@/lib/datetime"
import { UserName } from "@/components/user-avatar"

export const Route = createFileRoute("/audit-log_/$id")({
  // `from` carries the filtered list href so Back can return to it.
  validateSearch: (s: Record<string, unknown>): { from?: string } =>
    typeof s.from === "string" ? { from: s.from } : {},
  component: ChangeLogDetail,
})

/**
 * One change-log entry in full: the change's metadata, a
 * red/green Difference summary of exactly what changed, and the complete
 * Pre-/Post-Change row snapshots with the changed lines highlighted.
 */
function ChangeLogDetail() {
  const { id } = Route.useParams()
  const { from } = Route.useSearch()
  const back = useReturnTo(from)
  const nav = useNavigate()
  const { formatDateTime } = useDateFormat()
  const q = useQuery({
    queryKey: ["changelog-entry", id],
    queryFn: () => api<ChangeLogEntry>(`/api/changelog/${id}/`),
  })

  // The same object's full history, for Previous / Next navigation between
  // its changes (newest first, mirroring the History tab ordering).
  const e = q.data
  usePageTitle(e ? `${e.object_label} ${e.object_repr}` : null)
  const historyQ = useQuery({
    enabled: !!e,
    queryKey: ["changelog", e?.object_type, e?.object_id],
    queryFn: () =>
      apiAll<ChangeLogEntry>(
        `/api/changelog/?object_type=${e!.object_type}&object_id=${e!.object_id}`
      ),
  })
  const history = historyQ.data?.results ?? []
  const idx = history.findIndex((h) => h.id === id)
  // List is newest-first: "previous" = the older change, "next" = the newer.
  const older = idx >= 0 ? history[idx + 1] : undefined
  const newer = idx > 0 ? history[idx - 1] : undefined

  if (q.isLoading)
    return <p className="p-6 text-sm text-muted-foreground">Loading…</p>
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!e) return null

  const alive = e.action !== "delete" && e.object_exists
  const route = alive ? changeLogRoute(e.object_type) : undefined
  const listRoute = alive && !route ? objectListRoute(e.object_type) : undefined
  const changedFields = diffEntries(e).map(([f]) => f)
  // An event (a secret shown, a terminal opened) changed no field.
  const event = !e.pre_change && !e.post_change && !changedFields.length

  const changeRows: KvRow[] = [
    {
      label: "Time",
      value: (
        <span className="num text-[13px]">{formatDateTime(e.timestamp)}</span>
      ),
    },
    {
      label: "User",
      value: <UserName name={e.user_name || "system"} avatar={e.user_avatar} />,
    },
    {
      label: "Source",
      value: e.via ? (
        <Badge variant="outline">{VIA_LABEL[e.via] ?? e.via}</Badge>
      ) : (
        dash
      ),
    },
    {
      label: "Action",
      value: (
        <Badge variant={ACTION_VARIANT[e.action]} className="capitalize">
          {e.action_display}
        </Badge>
      ),
    },
    { label: "Object type", value: e.object_label },
    {
      label: "Object",
      value: route ? (
        <Link
          to={route}
          params={{ id: e.object_id }}
          className="link font-medium"
        >
          {e.object_repr}
        </Link>
      ) : listRoute ? (
        <Link to={listRoute} className="link font-medium">
          {e.object_repr}
        </Link>
      ) : (
        <span className="font-medium">{e.object_repr}</span>
      ),
    },
    ...(e.cause ? [{ label: "Because", value: e.cause }] : []),
    {
      label: "Request ID",
      value: e.request_id ? mono(e.request_id) : dash,
      copy: e.request_id || undefined,
    },
  ]
  const factRows: KvRow[] = (e.facts ?? []).map((f) => ({
    label: f.label,
    value: f.value,
  }))

  return (
    <div className="flex h-full flex-1 flex-col">
      <header className="flex h-14 shrink-0 [scrollbar-width:none] items-center gap-3 overflow-x-auto border-b border-border px-4 lg:px-6 [&::-webkit-scrollbar]:hidden [&>*]:shrink-0">
        <nav className="flex items-center gap-1.5 text-xs text-muted-foreground">
          {/* Back returns to the list AS IT WAS - a bare <Link to="/audit-log">
              drops the filters, which is maddening when you're working
              through several entries of one filtered view (#109). */}
          <Button
            variant="ghost"
            size="sm"
            className="h-6 px-1"
            onClick={() => back(() => nav({ to: "/audit-log" }))}
          >
            <ChevronLeft className="h-3 w-3" /> Change log
          </Button>
          <ChevronRight className="h-3 w-3 opacity-60" />
          <span className="font-semibold tracking-tight text-foreground">
            {e.object_label} {e.object_repr}
          </span>
        </nav>
        <div className="ml-auto flex shrink-0 items-center gap-1.5 whitespace-nowrap">
          <Button
            size="sm"
            variant="outline"
            className="shrink-0 flex-nowrap whitespace-nowrap"
            asChild={!!older}
            disabled={!older}
          >
            {older ? (
              <Link to="/audit-log/$id" params={{ id: older.id }}>
                <ChevronLeft className="h-3.5 w-3.5" /> Previous
              </Link>
            ) : (
              <>
                <ChevronLeft className="h-3.5 w-3.5" /> Previous
              </>
            )}
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="shrink-0 flex-nowrap whitespace-nowrap"
            asChild={!!newer}
            disabled={!newer}
          >
            {newer ? (
              <Link to="/audit-log/$id" params={{ id: newer.id }}>
                Next <ChevronRight className="h-3.5 w-3.5" />
              </Link>
            ) : (
              <>
                Next <ChevronRight className="h-3.5 w-3.5" />
              </>
            )}
          </Button>
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-auto p-4 lg:p-6">
        <div className="mx-auto max-w-7xl space-y-6">
          <div className="grid gap-6 lg:grid-cols-2">
            <KvCard title="Change" rows={changeRows} />
            {factRows.length > 0 ? (
              <KvCard title="Details" rows={factRows} />
            ) : (
              <DifferenceCard e={e} labels={e.related_labels} />
            )}
          </div>

          {factRows.length > 0 && changedFields.length > 0 && (
            <DifferenceCard e={e} labels={e.related_labels} />
          )}

          {!event && (
            <div className="grid gap-6 lg:grid-cols-2">
              <SnapshotCard
                title="Pre-change data"
                data={e.pre_change ?? null}
                changed={changedFields}
                tone="removed"
                labels={e.related_labels}
                hidden={e.hidden_related?.pre_change}
                emptyText={
                  e.action === "create"
                    ? "None - the object did not exist yet."
                    : "No snapshot recorded (entry predates snapshots)."
                }
              />
              <SnapshotCard
                title="Post-change data"
                data={e.post_change ?? null}
                changed={changedFields}
                tone="added"
                labels={e.related_labels}
                hidden={e.hidden_related?.post_change}
                emptyText={
                  e.action === "delete"
                    ? "None - the object was deleted."
                    : "No snapshot recorded (entry predates snapshots)."
                }
              />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

/** The red/green "what changed" summary. Updates show old vs new values of
 * the changed fields; creates show the new object, deletes the removed one. */
function DifferenceCard({
  e,
  labels,
}: {
  e: ChangeLogEntry
  labels?: Record<string, string>
}) {
  const fields = diffEntries(e)
  const removed: Record<string, unknown> = {}
  const added: Record<string, unknown> = {}
  const removedHidden: string[] = []
  const addedHidden: string[] = []
  if (e.action === "update") {
    for (const [f, c] of fields) {
      removed[f] = c.old
      added[f] = c.new
      if (c.old_hidden) removedHidden.push(f)
      if (c.new_hidden) addedHidden.push(f)
    }
  } else if (e.action === "delete") {
    removedHidden.push(...(e.hidden_related?.pre_change ?? []))
  } else {
    addedHidden.push(...(e.hidden_related?.post_change ?? []))
  }
  const removedData =
    e.action === "delete"
      ? (e.pre_change ?? null)
      : e.action === "update"
        ? removed
        : null
  const addedData =
    e.action === "create"
      ? (e.post_change ?? null)
      : e.action === "update"
        ? added
        : null

  return (
    <section>
      <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
        Difference
      </h2>
      <div className="space-y-3">
        {removedData && Object.keys(removedData).length > 0 && (
          <DiffBlock
            data={removedData}
            tone="removed"
            labels={labels}
            hidden={removedHidden}
          />
        )}
        {addedData && Object.keys(addedData).length > 0 && (
          <DiffBlock
            data={addedData}
            tone="added"
            labels={labels}
            hidden={addedHidden}
          />
        )}
        {!removedData && !addedData && (
          <p className="text-[13px] text-muted-foreground">
            No field-level differences recorded.
          </p>
        )}
      </div>
    </section>
  )
}

const TONE = {
  removed: {
    block:
      "border-red-200 bg-red-50 text-red-900 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200",
    line: "bg-red-100/80 dark:bg-red-950/50",
  },
  added: {
    block:
      "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-emerald-200",
    line: "bg-emerald-100/80 dark:bg-emerald-950/50",
  },
} as const

function DiffBlock({
  data,
  tone,
  labels,
  hidden,
}: {
  data: Record<string, unknown>
  tone: keyof typeof TONE
  labels?: Record<string, string>
  hidden?: string[]
}) {
  return (
    <div className={`rounded-lg border p-3 ${TONE[tone].block}`}>
      <dl className="space-y-0.5 font-mono text-[12px]">
        {Object.entries(data).map(([k, v]) => (
          <div key={k} className="flex gap-2">
            <dt className="shrink-0">{k}:</dt>
            <dd className="min-w-0 break-all whitespace-pre-wrap">
              <FieldValue
                value={v}
                labels={labels}
                hidden={hidden?.includes(k)}
              />
            </dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

/** A full row snapshot, one `key: value` line per field, with the fields that
 * changed in this entry tinted red (pre) / green (post). */
function SnapshotCard({
  title,
  data,
  changed,
  tone,
  emptyText,
  labels,
  hidden,
}: {
  title: string
  data: Record<string, unknown> | null
  changed: string[]
  tone: keyof typeof TONE
  emptyText: string
  labels?: Record<string, string>
  hidden?: string[]
}) {
  return (
    <section>
      <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
        {title}
      </h2>
      <div className="overflow-hidden rounded-lg border border-border">
        {data === null ? (
          <p className="px-4 py-6 text-[13px] text-muted-foreground">
            {emptyText}
          </p>
        ) : (
          <dl className="px-3 py-2 font-mono text-[12px] leading-5">
            {Object.entries(data).map(([k, v]) => (
              <div
                key={k}
                className={
                  "flex gap-2 rounded-sm px-1 " +
                  (changed.includes(k) ? TONE[tone].line : "")
                }
              >
                <dt className="shrink-0 text-muted-foreground">{k}:</dt>
                <dd className="min-w-0 break-all whitespace-pre-wrap">
                  <FieldValue
                    value={v}
                    labels={labels}
                    hidden={hidden?.includes(k)}
                  />
                </dd>
              </div>
            ))}
          </dl>
        )}
      </div>
    </section>
  )
}

/** JSON-ish value rendering: strings quoted, null/numbers/bools plain,
 * objects pretty-printed - matching what the snapshot actually stores. */
function fmtValue(v: unknown): string {
  if (v === undefined) return "null"
  if (v !== null && typeof v === "object") return JSON.stringify(v, null, 2)
  return JSON.stringify(v)
}

/** Renders a snapshot/diff value. When the value is a UUID the backend
 * resolved to a related object (site, device, interface…), show the human
 * name and keep the raw UUID beside it, muted - so the log reads in names
 * without losing the exact reference. Everything else renders as raw JSON. */
function FieldValue({
  value,
  labels,
  hidden,
}: {
  value: unknown
  labels?: Record<string, string>
  hidden?: boolean
}) {
  // A related row the caller may not view: neither its name nor its id.
  if (hidden) return <span className="text-muted-foreground">hidden</span>
  if (typeof value === "string" && labels && labels[value]) {
    return (
      <span>
        <span className="font-sans font-medium">{labels[value]}</span>{" "}
        <span className="text-muted-foreground/70">{value}</span>
      </span>
    )
  }
  return <>{fmtValue(value)}</>
}
