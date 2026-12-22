import { useEffect, useMemo, useState } from "react"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil, X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  BackgroundRun,
  ChangeSet,
  ChangeSetChange,
  ChangeSetChanges,
  ChangeSetConflict,
  PlanningChangeLine,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { followRun } from "@/lib/follow-run"
import { useWorkingSet } from "@/lib/change-set"
import { OBJECT_DETAIL_ROUTES } from "@/lib/object-routes"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { TimeCell } from "@/components/cells/time-ago"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import {
  ChangeSetDialog,
  ChangeSetStateBadge,
  changeCount,
  countsText,
  invalidateChangeSets,
  useWorkIn,
} from "@/components/change-sets/parts"

// One change set: what it adds, changes and deletes, what stands in its way,
// and the two steps that put it live (docs/features/change-sets.md).

export const Route = createFileRoute("/change-sets/$id")({
  validateSearch: (s: Record<string, unknown>) => ({
    ...(typeof s.tab === "string" ? { tab: s.tab } : {}),
    ...(typeof s.change === "string" ? { change: s.change } : {}),
  }),
  component: ChangeSetPage,
})

const KIND: Record<
  ChangeSetChange["kind"],
  { label: string; variant: "success" | "info" | "destructive" }
> = {
  create: { label: "Add", variant: "success" },
  update: { label: "Change", variant: "info" },
  delete: { label: "Delete", variant: "destructive" },
}

const STATUS: Record<
  NonNullable<ChangeSetChange["status"]>,
  {
    label: string
    variant: "success" | "warning" | "destructive" | "secondary"
  }
> = {
  ok: { label: "Ready", variant: "success" },
  conflict: { label: "Conflict", variant: "warning" },
  error: { label: "Can’t merge", variant: "destructive" },
  waiting: { label: "Waiting", variant: "secondary" },
}

type Show = "all" | ChangeSetChange["kind"] | "problems"

function ChangeSetPage() {
  const { id } = Route.useParams()
  const set = useQuery({
    queryKey: ["change-set", id],
    queryFn: () => api<ChangeSet>(`/api/change-sets/${id}/`),
  })
  const changes = useQuery({
    queryKey: ["change-set", id, "changes"],
    queryFn: () => api<ChangeSetChanges>(`/api/change-sets/${id}/changes/`),
  })
  const failed = set.error ?? changes.error
  if (failed)
    return (
      <div className="p-6">
        <QueryError error={failed} />
      </div>
    )
  if (!set.data || !changes.data) return <Loading />
  return <Body set={set.data} data={changes.data} />
}

function also(c: ChangeSetChange): string {
  if (!c.also.length) return ""
  const list = c.also.map((a) => `${a.count} ${a.label}`).join(", ")
  return c.kind === "delete" ? `Also deletes ${list}` : `With ${list}`
}

/** One line of what a change does; the row opens for the rest. */
function Summary({ c }: { c: ChangeSetChange }) {
  if (c.conflicts.length)
    return (
      <span>
        {c.conflicts.map((x) => x.label).join(", ")} changed live meanwhile
      </span>
    )
  if (c.errors.length) return <span>{c.errors.join(" ")}</span>
  const lines = c.display
    .filter((d) => c.kind !== "create" || d.to !== c.name)
    .map((d) =>
      c.kind === "create"
        ? `${d.label} ${d.to}`
        : `${d.label}: ${d.from || "empty"} → ${d.to || "empty"}`
    )
  return (
    <span className="text-muted-foreground">
      {[...lines, also(c)].filter(Boolean).join(" · ")}
    </span>
  )
}

function ObjectName({ c, live }: { c: ChangeSetChange; live: boolean }) {
  const route = OBJECT_DETAIL_ROUTES[c.object_type]
  const linked = live ? c.kind !== "delete" : c.kind === "update"
  return linked && route && c.object_id ? (
    <Link
      to={route}
      params={{ id: c.object_id }}
      className="link font-medium"
      onClick={(e) => e.stopPropagation()}
    >
      {c.name}
    </Link>
  ) : (
    <span className="font-medium">{c.name}</span>
  )
}

/** The object's own form, with what the set holds in place. Only while working
 * in the set: anywhere else the form would save live. */
function EditChange({ c }: { c: ChangeSetChange }) {
  const route = OBJECT_DETAIL_ROUTES[c.object_type]
  if (c.kind === "delete" || !route || !c.object_id) return null
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="ghost" size="icon" className="h-7 w-7" asChild>
          <Link
            to={`${route.replace("$id", c.object_id)}/edit` as never}
            aria-label={`Edit ${c.name}`}
            onClick={(e) => e.stopPropagation()}
          >
            <Pencil className="h-3.5 w-3.5" />
          </Link>
        </Button>
      </TooltipTrigger>
      <TooltipContent>Edit</TooltipContent>
    </Tooltip>
  )
}

function Body({ set, data }: { set: ChangeSet; data: ChangeSetChanges }) {
  const qc = useQueryClient()
  const work = useWorkIn()
  const working = useWorkingSet()
  const { canDo } = useMe()
  const search = Route.useSearch()
  const [tab, setTab] = useUrlTab<"changes" | "history">("changes")
  const [show, setShow] = useState<Show>("all")
  const [editing, setEditing] = useState(false)
  const [asking, setAsking] = useState<"merge" | "close" | null>(null)
  const open = set.state === "open"
  // Holding changes this person can't see, a set is theirs to read only.
  const may = canDo("changeset", "change") && !data.hidden
  const { changes, review } = data
  const here = working?.id === set.id
  const total = changeCount(set)
  const problems = changes.filter((c) => c.status && c.status !== "ok")

  const put = (fresh: ChangeSetChanges) => {
    qc.setQueryData(["change-set", set.id, "changes"], fresh)
    void qc.invalidateQueries({ queryKey: ["change-set", set.id], exact: true })
    void qc.invalidateQueries({ queryKey: ["change-set", set.id, "touched"] })
    void qc.invalidateQueries({ queryKey: ["change-sets"] })
  }
  const post = <T,>(path: string, body?: unknown) =>
    api<T>(`/api/change-sets/${set.id}/${path}/`, {
      method: "POST",
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  const reviewing = useMutation({
    mutationFn: () => post<ChangeSetChanges>("review"),
    onSuccess: (fresh) => {
      put(fresh)
      setShow(fresh.review && !fresh.review.ok ? "problems" : "all")
    },
    onError: (e) => apiErrorToast(e),
  })
  const [merged, setMerged] = useState("Merging…")
  const merging = useMutation({
    mutationFn: async () => {
      const out = await post<ChangeSet | { run: BackgroundRun }>("merge", {
        token: review?.token,
        background: true,
      })
      if (!("run" in out)) return out
      // A large set merges by itself, also when this page is left.
      const all = out.run.total ?? 0
      setMerged(`Merging… 0 / ${all}`)
      const run = await followRun(out.run, (r) =>
        setMerged(`Merging… ${r.done} / ${all}`)
      )
      if (run.state !== "done")
        throw new Error(run.detail || "The merge was cancelled.")
      return set
    },
    onSuccess: (done) => {
      setAsking(null)
      if (here) work(null)
      // Every list may hold something new.
      void qc.invalidateQueries()
      toast.success(`Merged ${done.name}`)
    },
    onError: async (e) => {
      setAsking(null)
      apiErrorToast(e)
      // The run left its report: what stands in the way, first.
      await qc.invalidateQueries({ queryKey: ["change-set", set.id] })
      setShow("problems")
    },
  })
  const moving = useMutation({
    mutationFn: (to: "close" | "reopen") => post<ChangeSet>(to),
    onSuccess: (_d, to) => {
      setAsking(null)
      if (to === "close" && here) work(null)
      invalidateChangeSets(qc)
    },
    onError: (e) => apiErrorToast(e),
  })
  const settling = useMutation({
    mutationFn: (v: { change: string; field?: string; keep?: string }) =>
      v.field
        ? post<ChangeSetChanges>(`changes/${v.change}/settle`, {
            field: v.field,
            keep: v.keep,
          })
        : post<ChangeSetChanges>(`changes/${v.change}/remove`),
    onSuccess: put,
    onError: (e) => apiErrorToast(e),
  })

  const shown = changes.filter((c) =>
    show === "all"
      ? true
      : show === "problems"
        ? !!c.status && c.status !== "ok"
        : c.kind === show
  )
  // Filtered to problems and none left: everything again.
  useEffect(() => {
    if (show === "problems" && review?.ok !== false) setShow("all")
  }, [show, review?.ok])

  const columns = useMemo<SimpleColumn<ChangeSetChange>[]>(
    () => [
      {
        id: "kind",
        header: "Change",
        cell: (c) => (
          <Badge variant={KIND[c.kind].variant}>{KIND[c.kind].label}</Badge>
        ),
      },
      {
        id: "type",
        header: "Type",
        cell: (c) => (
          <span className="text-muted-foreground">{c.type_label}</span>
        ),
      },
      {
        id: "name",
        header: "Object",
        cell: (c) => <ObjectName c={c} live={set.state === "merged"} />,
      },
      {
        id: "what",
        header: "What",
        flex: true,
        cell: (c) => <Summary c={c} />,
      },
      ...(review && open
        ? [
            {
              id: "status",
              header: "Review",
              cell: (c: ChangeSetChange) =>
                c.status && (
                  <Badge variant={STATUS[c.status].variant}>
                    {STATUS[c.status].label}
                  </Badge>
                ),
            },
          ]
        : []),
      ...(open && may
        ? [
            {
              id: "remove",
              header: "",
              align: "right" as const,
              cell: (c: ChangeSetChange) => (
                <span className="flex justify-end">
                  {here && <EditChange c={c} />}
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7"
                        aria-label={`Take out ${c.name}`}
                        disabled={settling.isPending}
                        onClick={(e) => {
                          e.stopPropagation()
                          settling.mutate({ change: c.id })
                        }}
                      >
                        <X className="h-3.5 w-3.5" />
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent>Take out</TooltipContent>
                  </Tooltip>
                </span>
              ),
            },
          ]
        : []),
    ],
    [review, open, may, here, set.state, settling]
  )

  const items: { value: Show; label: string; count: number }[] = [
    { value: "all", label: "All", count: changes.length },
    ...(["create", "update", "delete"] as const).map((k) => ({
      value: k,
      label: { create: "Added", update: "Changed", delete: "Deleted" }[k],
      count: changes.filter((c) => c.kind === k).length,
    })),
    { value: "problems", label: "Problems", count: problems.length },
  ]

  // "All" and one kind say the same thing twice.
  const filters = items.filter((i) => i.value === "all" || i.count > 0)

  return (
    <DetailShell
      backTo="/change-sets"
      backLabel="Change sets"
      title={set.name}
      actions={
        may && (
          <>
            {open && !here && (
              <Button variant="outline" size="sm" onClick={() => work(set)}>
                Work in this set
              </Button>
            )}
            {open && total > 0 && (
              <Button
                variant={review?.ok ? "outline" : "default"}
                size="sm"
                disabled={reviewing.isPending}
                onClick={() => reviewing.mutate()}
              >
                {reviewing.isPending
                  ? "Reviewing…"
                  : review
                    ? "Review again"
                    : "Review"}
              </Button>
            )}
            {open && review?.ok && (
              <Button size="sm" onClick={() => setAsking("merge")}>
                Merge
              </Button>
            )}
            {set.state !== "merged" && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setEditing(true)}
              >
                <Pencil className="h-3.5 w-3.5" /> Edit
              </Button>
            )}
            {open && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setAsking("close")}
              >
                Close
              </Button>
            )}
            {set.state === "closed" && (
              <Button
                variant="outline"
                size="sm"
                disabled={moving.isPending}
                onClick={() => moving.mutate("reopen")}
              >
                {moving.isPending ? "Reopening…" : "Reopen"}
              </Button>
            )}
          </>
        )
      }
      hero={
        <DetailHero
          title={set.name}
          badges={<ChangeSetStateBadge set={set} />}
          description={set.description}
          subtitle={
            <span className="num">
              {countsText(set.counts)}
              {" · "}
              {set.state === "merged" && set.merged_at ? (
                <>
                  Merged by {set.merged_by_username ?? "somebody"}{" "}
                  <TimeCell iso={set.merged_at} />
                </>
              ) : (
                <>By {set.created_by_username ?? "somebody"}</>
              )}
              {open && review && (
                <>
                  {" · Reviewed "}
                  <TimeCell iso={review.at} />
                </>
              )}
            </span>
          }
        />
      }
      tabs={[
        { value: "changes", label: "Changes", count: total },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="changes">
        {total === 0 ? (
          <EmptyState title="No changes yet.">
            {here
              ? "Add, edit or delete on any page. It is collected here."
              : "Work in this set, and what you save on any page is collected here."}
          </EmptyState>
        ) : (
          <div className="grid gap-3">
            <div className="flex flex-wrap items-center gap-3 empty:hidden">
              {filters.length > 2 && (
                <SegmentedTabs<Show>
                  label="Changes shown"
                  value={show}
                  onValueChange={setShow}
                  items={filters}
                />
              )}
              {data.hidden > 0 && (
                <span className="text-[13px] text-muted-foreground">
                  {data.hidden} more you can’t see, so you can’t review or merge
                  this set.
                </span>
              )}
              {review?.errors.map((e) => (
                <span key={e} className="text-[13px] text-destructive">
                  {e}
                </span>
              ))}
            </div>
            <SimpleTable
              columns={columns}
              data={shown}
              getRowKey={(c) => c.id}
              rowProps={(c): Record<`data-${string}`, string> =>
                c.id === search.change ? { "data-hot": "" } : {}
              }
              renderExpanded={(c) => (
                <ChangeDetail
                  c={c}
                  merged={set.state === "merged"}
                  settle={
                    open && may
                      ? (field, keep) =>
                          settling.mutate({ change: c.id, field, keep })
                      : undefined
                  }
                  pending={settling.isPending}
                />
              )}
            />
          </div>
        )}
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="planning.changeset" objectId={set.id} />
      </DetailTab>
      {editing && <ChangeSetDialog set={set} onOpenChange={setEditing} />}
      <ConfirmDialog
        open={asking === "merge"}
        onOpenChange={(o) => !o && setAsking(null)}
        title={`Merge ${set.name}?`}
        description={`${countsText(set.counts)}. All of it goes live now, in one step.`}
        confirmLabel="Merge"
        pendingLabel={merged}
        destructive={false}
        pending={merging.isPending}
        onConfirm={() => merging.mutate()}
      />
      <ConfirmDialog
        open={asking === "close"}
        onOpenChange={(o) => !o && setAsking(null)}
        title={`Close ${set.name}?`}
        description="Nothing goes live. You can reopen it later."
        confirmLabel="Close change set"
        pendingLabel="Closing…"
        destructive={false}
        pending={moving.isPending}
        onConfirm={() => moving.mutate("close")}
      />
    </DetailShell>
  )
}

/** The whole of one change: every value, and per conflict the two to pick
 * from. */
function ChangeDetail({
  c,
  merged,
  settle,
  pending,
}: {
  c: ChangeSetChange
  merged: boolean
  settle?: (field: string, keep: "mine" | "live") => void
  pending: boolean
}) {
  const conflict = new Map(c.conflicts.map((x) => [x.field, x]))
  const isNew = c.kind === "create"
  const value = (v: string) =>
    v || <span className="text-muted-foreground">Empty</span>
  const columns: SimpleColumn<PlanningChangeLine>[] = [
    { id: "field", header: "Field", cell: (d) => d.label },
    ...(isNew
      ? []
      : [
          {
            id: "live",
            header: merged ? "Before" : "Live",
            cell: (d: PlanningChangeLine) => {
              const x: ChangeSetConflict | undefined = conflict.get(d.field)
              return (
                <span className="flex items-center gap-2">
                  {value(x ? x.live : d.from)}
                  {x && <Badge variant="warning">Was {x.was || "empty"}</Badge>}
                </span>
              )
            },
          },
        ]),
    {
      id: "to",
      header: isNew ? "Value" : merged ? "After" : "In this set",
      flex: true,
      cell: (d) => value(d.to),
    },
    ...(!isNew && settle
      ? [
          {
            id: "pick",
            header: "",
            align: "right" as const,
            cell: (d: PlanningChangeLine) =>
              conflict.has(d.field) ? (
                <span className="flex justify-end gap-1.5">
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7"
                    disabled={pending}
                    onClick={() => settle(d.field, "live")}
                  >
                    Keep live
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7"
                    disabled={pending}
                    onClick={() => settle(d.field, "mine")}
                  >
                    Keep this set’s
                  </Button>
                </span>
              ) : c.display.length > 1 ? (
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7"
                  disabled={pending}
                  onClick={() => settle(d.field, "live")}
                >
                  Take out
                </Button>
              ) : null,
          },
        ]
      : []),
  ]
  return (
    <div className="grid gap-2 whitespace-normal">
      {/* One is on the row already. */}
      {(c.errors.length > 1 ? c.errors : []).map((e) => (
        <p key={e} className="text-[13px] text-destructive">
          {e}
        </p>
      ))}
      {c.display.length > 0 && (
        <SimpleTable
          columns={columns}
          data={c.display}
          getRowKey={(d) => d.field}
        />
      )}
      <p className="text-[12px] text-muted-foreground">
        {[also(c), `Added by ${c.added_by ?? "somebody"}`]
          .filter(Boolean)
          .join(" · ")}
      </p>
    </div>
  )
}
