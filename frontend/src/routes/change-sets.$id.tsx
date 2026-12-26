import { Fragment, useEffect, useMemo, useState } from "react"
import type { ComponentType } from "react"
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Eye, Pencil, Undo2, X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  ApprovalKind,
  BackgroundRun,
  ChangeSet,
  ChangeSetChange,
  ChangeSetChanges,
  ChangeSetConflict,
  ChangeSetEvent,
  PlanningChangeLine,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { followRun } from "@/lib/follow-run"
import { lookAt, useView, useWorkingSet } from "@/lib/change-set"
import { OBJECT_DETAIL_ROUTES } from "@/lib/object-routes"
import { useDateFormat } from "@/lib/datetime"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { proposerText } from "@/components/write-mode"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { DIFF_NEW, DIFF_OLD } from "@/components/diff-value"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import {
  RuleCheckTable,
  hasRuleNews,
} from "@/components/compliance/rule-checks"
import {
  KeepOrDelete,
  UndoButton,
  UndoWord,
  keptText,
  roundWords,
} from "@/components/change-sets/undo"
import type { Settle } from "@/components/change-sets/undo"
import {
  ApprovalsTable,
  ChangeSetOverview,
  DecideDialog,
  GatedButton,
  hasPlan,
  usePlannedTime,
} from "@/components/change-sets/approvals"
import {
  AskAbout,
  ChangeSetActivityList,
  STEP,
} from "@/components/change-sets/activity"
import { ReasonDialog } from "@/components/change-sets/reason-dialog"
import { TimeCell } from "@/components/cells/time-ago"
import { Badge } from "@/components/ui/badge"
import { AlsoIn } from "@/components/change-sets/also-in"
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
  isLive,
  useFreshPages,
  useWorkIn,
  wasMerged,
} from "@/components/change-sets/parts"
import { PersonLink } from "@/components/user-avatar"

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
  restore: { label: "Bring back", variant: "success" },
}

const STATUS: Record<
  Exclude<NonNullable<ChangeSetChange["status"]>, "kept">,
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

/** Not live before the change runs: a new object, or a deleted one back. */
const isBorn = (c: ChangeSetChange) =>
  c.kind === "create" || c.kind === "restore"

/** What stands in the way of merging. */
const isProblem = (c: ChangeSetChange) =>
  !!c.status && c.status !== "ok" && c.status !== "kept"

type Show = "all" | "kept" | ChangeSetChange["kind"] | "problems"

interface ToolProps {
  label: string
  /** What it does, for somebody who sees it for the first time. */
  hint?: string
  /** In the bar; else under More. */
  out: boolean
  icon?: ComponentType<{ className?: string }>
  primary?: boolean
  disabled?: boolean
  onClick: () => void
}

/** `children` with what it does beside it, if there is something to say. */
function Hinted({
  hint,
  side,
  children,
}: {
  hint?: string
  side?: "left"
  children: React.ReactElement
}) {
  if (!hint) return children
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side={side}>{hint}</TooltipContent>
    </Tooltip>
  )
}

function Tool({
  label,
  hint,
  icon: Icon,
  primary,
  disabled,
  onClick,
}: ToolProps) {
  const button = (
    <Button
      variant={primary ? "default" : "outline"}
      size="sm"
      disabled={disabled}
      onClick={onClick}
    >
      {Icon && <Icon className="h-3.5 w-3.5" />} {label}
    </Button>
  )
  return <Hinted hint={hint}>{button}</Hinted>
}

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
  if (c.errors.length) return <span>{c.errors.join(" ")}</span>
  if (c.kept)
    return <span className="text-muted-foreground">{keptText(c)}</span>
  if (c.kind === "delete" && c.conflicts.length)
    return (
      <span>
        {[
          c.conflicts.some((x) => x.label !== "Used by") ? "Edited since" : "",
          ...c.conflicts
            .filter((x) => x.label === "Used by")
            .map((x) => `Used by ${x.live}`),
        ]
          .filter(Boolean)
          .join(" · ")}
      </span>
    )
  if (c.conflicts.length)
    return (
      <span>
        {c.conflicts.map((x) => x.label).join(", ")} changed live meanwhile
      </span>
    )
  const lines = c.display
    .filter((d) => !isBorn(c) || d.to !== c.name)
    .map((d) =>
      isBorn(c)
        ? `${d.label} ${d.to}`
        : `${d.label}: ${d.from || "empty"} → ${d.to || "empty"}`
    )
  return (
    <span className="text-muted-foreground">
      {[...lines, also(c), ...c.notes].filter(Boolean).join(" · ")}
    </span>
  )
}

function ObjectName({ c, live }: { c: ChangeSetChange; live: boolean }) {
  const route = OBJECT_DETAIL_ROUTES[c.object_type]
  // Live before a merge: what it edits or deletes. After it: all but those.
  const linked = live ? c.kind !== "delete" || !!c.kept : !isBorn(c)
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

/** Take a change out of the set. Out of an undo, that keeps the object it
 * would delete, and what that needs; the same button takes the choice back. */
function TakeOut({
  c,
  keeps,
  pending,
  onClick,
}: {
  c: ChangeSetChange
  keeps: boolean
  pending: boolean
  onClick: () => void
}) {
  if (c.kept && !c.kept.chosen) return null
  const label = c.kept
    ? "Don’t keep it"
    : keeps && c.kind === "delete"
      ? "Keep it"
      : "Take out"
  const Icon = c.kept ? Undo2 : X
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="h-7 w-7"
          aria-label={`${label}: ${c.name}`}
          disabled={pending}
          onClick={(e) => {
            e.stopPropagation()
            onClick()
          }}
        >
          <Icon className="h-3.5 w-3.5" />
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}

/** What the people working on it have to know now: why it came back, why the
 * approval is gone, or that nobody approved what went live. */
function LastWord({ set, event }: { set: ChangeSet; event?: ChangeSetEvent }) {
  const says =
    event &&
    (set.state === "open" || set.state === "submitted"
      ? event.kind === "sent_back" || event.kind === "withdrawn"
      : event.kind === "merged_unapproved")
  if (!says) return null
  return (
    <p className="mb-3 flex items-baseline gap-2 text-[13px]">
      <Badge variant={STEP[event.kind]}>{event.label}</Badge>
      <span className="whitespace-pre-wrap">
        {(event.kind !== "withdrawn" || event.own) && (
          <>
            <By name={event.by} id={event.by_id} />
            {event.comment && ": "}
          </>
        )}
        {event.comment}
      </span>
    </p>
  )
}

function Body({ set, data }: { set: ChangeSet; data: ChangeSetChanges }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const work = useWorkIn()
  const working = useWorkingSet()
  const { canDo, me } = useMe()
  const search = Route.useSearch()
  // Somebody decides on the whole of it, or it says more than its name.
  const overview =
    data.approval.required || data.approval.business || hasPlan(set)
  const [tab, setTab] = useUrlTab<
    "overview" | "changes" | "activity" | "history"
  >(
    overview && !search.change ? "overview" : "changes",
    "tab",
    overview
      ? ["overview", "changes", "activity", "history"]
      : ["changes", "activity", "history"]
  )
  const [show, setShow] = useState<Show>("all")
  const [editing, setEditing] = useState(false)
  const [asking, setAsking] = useState<
    | "merge"
    | "close"
    | "send-back"
    | "unapproved"
    | "past-rule"
    | "outside"
    | "decide"
    | "submit"
    | "withdraw"
    | null
  >(null)
  // Still worked on: it takes changes, whether or not somebody approved it.
  const open = isLive(set.state)
  // Holding changes this person can't see, a set is theirs to read only.
  const may = canDo("changeset", "change") && !data.hidden
  const { changes, review, approval, events } = data
  // Approval: asked for, and is it the reader's to give?
  const waits = approval.required && !(set.state === "approved" && approval.met)
  const lacks = (kind: ApprovalKind) =>
    approval.asks.some((a) => a.kind === kind && a.given.length < a.people)
  const approves =
    canDo("changeset", "approve") &&
    !data.hidden &&
    (lacks("technical") || !approval.required)
  const decides = canDo("changeset", "approve_business") && lacks("business")
  const merges = canDo("changeset", "merge") && !data.hidden
  const rules = review?.rules
  // A compliance rule set to block: only a reason and its own right get past.
  const stopped = !!rules?.blocked
  const mayPast =
    stopped &&
    !!rules.may_override &&
    (!waits || canDo("changeset", "merge_unapproved"))
  const here = working?.id === set.id
  const looking = useView()?.id === set.id && !here
  const fresh = useFreshPages()
  const total = changeCount(set)
  const live = wasMerged(set)
  // An undo, or merging again after one: said in its own words.
  const round = set.origin ? roundWords(set) : null
  const plain = round ? round.title.slice(0, -1) : `Merge ${set.name}`
  const lastRound = events.find((e) => e.round)
  const problems = changes.filter(isProblem)
  const planned = usePlannedTime(set)
  const format = useDateFormat()
  const starts =
    set.planned_from &&
    (format.formatDate(set.planned_from) ===
    format.formatDate(new Date().toISOString())
      ? format.formatTime(set.planned_from)
      : format.formatDateTime(set.planned_from))
  const approvers = new Map(
    approval.asks.flatMap((a) => a.given.map((g) => [g.by, g.by_id] as const))
  )
  const approvedBy = approvers.size ? (
    [...approvers].map(([name, id], i) => (
      <Fragment key={name}>
        {i > 0 && ", "}
        <PersonLink name={name} id={id} />
      </Fragment>
    ))
  ) : set.approved_by_username ? (
    <By name={set.approved_by_username} />
  ) : null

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
  const refresh = () =>
    qc.invalidateQueries({ queryKey: ["change-set", set.id] })
  // A large undo is reviewed or approved by itself, also when this page is
  // left; coming back finds it here.
  const going = data.run
  const [at, setAt] = useState(0)
  useEffect(() => {
    if (!going) return
    let mounted = true
    setAt(going.done)
    void followRun(going, (r) => mounted && setAt(r.done))
      .then((r) => {
        if (!mounted) return
        if (r.state === "failed") toast.error(r.detail)
        else if (r.state === "done" && going.approves) toast.success("Approved")
        void invalidateChangeSets(qc)
      })
      .catch((e: unknown) => mounted && apiErrorToast(e))
    return () => {
      mounted = false
    }
    // Per run: its progress is followed, not read again with the page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [going?.id])
  const progress = (what: string) =>
    going ? `${what} ${at} / ${going.total}` : what
  const reviewing = useMutation({
    mutationFn: () =>
      post<ChangeSetChanges | { run: BackgroundRun }>("review", {
        background: true,
      }),
    onSuccess: (fresh) => {
      if (!("changes" in fresh)) return refresh()
      put(fresh)
      setShow(fresh.review && !fresh.review.ok ? "problems" : "all")
    },
    onError: (e) => apiErrorToast(e),
  })
  const step = useMutation({
    mutationFn: (v: {
      path:
        | "submit"
        | "approve"
        | "approve-business"
        | "send-back"
        | "withdraw-approval"
      body?: unknown
    }) =>
      post<ChangeSet | { run: BackgroundRun }>(v.path, {
        ...(v.body ?? {}),
        background: true,
      }),
    onSuccess: (done, v) => {
      setAsking(null)
      if ("run" in done) return refresh()
      invalidateChangeSets(qc)
      toast.success(
        {
          submit: "Submitted for approval",
          approve: "Approved",
          "approve-business": "Approved",
          "send-back": "Sent back",
          "withdraw-approval": "Approval withdrawn",
        }[v.path]
      )
    },
    onError: (e) => {
      apiErrorToast(e)
      invalidateChangeSets(qc)
    },
  })
  const busy = round?.busy ?? "Merging"
  const [merged, setMerged] = useState(`${busy}…`)
  const merging = useMutation({
    mutationFn: async (why: {
      reason?: string
      past_rule?: string
      outside_window?: string
    }) => {
      const out = await post<ChangeSet | { run: BackgroundRun }>("merge", {
        token: review?.token,
        background: true,
        ...why,
      })
      if (!("run" in out)) return out
      // A large set merges by itself, also when this page is left.
      const all = out.run.total ?? 0
      setMerged(`${busy}… 0 / ${all}`)
      const run = await followRun(out.run, (r) =>
        setMerged(`${busy}… ${r.done} / ${all}`)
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
      toast.success(round?.done ?? `Merged ${done.name}`)
      // The set it belongs to has the state, and the way on.
      if (set.origin)
        void nav({ to: "/change-sets/$id", params: { id: set.origin.id } })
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
        ? isProblem(c)
        : show === "kept"
          ? !!c.kept
          : c.kind === show && !c.kept
  )
  // Filtered to problems and none left: everything again.
  useEffect(() => {
    if (show === "problems" && !problems.length) setShow("all")
  }, [show, problems.length])

  // Asked to decide, somebody needs two buttons; the rest is under More. Not
  // while it has to be reviewed again, or for who works on it themselves.
  const deciding =
    set.state !== "open" &&
    open &&
    waits &&
    !approval.worked &&
    !!review &&
    !review.stale &&
    ((approves && !approval.blocked) || (decides && !approval.business_blocked))
  // What is left is to merge it, or to take one's word back.
  const gave = approval.mine.length > 0
  const calm = deciding || gave || (set.state === "approved" && !waits)
  // The time it is planned for comes, and goes, with the page open.
  const early =
    approval.outside &&
    !!set.planned_from &&
    Date.parse(set.planned_from) > Date.now()
  const nextTime = [set.planned_from, set.planned_to]
    .map((t) => (t ? Date.parse(t) : 0))
    .find((t) => t > Date.now())
  useEffect(() => {
    if (!open || !nextTime) return
    // A timer holds no more than 24 days.
    const wait = Math.min(nextTime - Date.now() + 1000, 2_000_000_000)
    const timer = setTimeout(
      () =>
        void qc.invalidateQueries({
          queryKey: ["change-set", set.id, "changes"],
        }),
      wait
    )
    return () => clearTimeout(timer)
  }, [open, nextTime, qc, set.id])
  // Taking a change out would make an approver one who worked on it.
  const mayTake = open && may && !deciding

  const columns = useMemo<SimpleColumn<ChangeSetChange>[]>(
    () => [
      {
        id: "kind",
        header: "Change",
        cell: (c) => (
          <Badge variant={c.kept ? "secondary" : KIND[c.kind].variant}>
            {c.kept
              ? "Keep"
              : c.kind === "update" && set.origin && !set.redo
                ? "Change back"
                : KIND[c.kind].label}
          </Badge>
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
        cell: (c) => <ObjectName c={c} live={live} />,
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
                c.status &&
                c.status !== "kept" && (
                  <Badge variant={STATUS[c.status].variant}>
                    {STATUS[c.status].label}
                  </Badge>
                ),
            },
          ]
        : []),
      {
        id: "remove",
        header: "",
        align: "right" as const,
        cell: (c) => (
          <span className="flex justify-end">
            <AskAbout set={set.id} change={c} />
            {mayTake && here && <EditChange c={c} />}
            {mayTake && (
              <TakeOut
                c={c}
                keeps={!!set.origin}
                pending={settling.isPending}
                onClick={() =>
                  settling.mutate(
                    c.kept
                      ? { change: c.id, field: "object", keep: "ask" }
                      : { change: c.id }
                  )
                }
              />
            )}
          </span>
        ),
      },
    ],
    [review, open, mayTake, here, live, set.id, set.origin, set.redo, settling]
  )

  const items: { value: Show; label: string; count: number }[] = [
    { value: "all", label: "All", count: changes.length },
    ...(["create", "restore", "update", "delete"] as const).map((k) => ({
      value: k,
      label: {
        create: "Added",
        restore: "Brought back",
        update: "Changed",
        delete: "Deleted",
      }[k],
      count: changes.filter((c) => c.kind === k && !c.kept).length,
    })),
    {
      value: "kept",
      label: "Kept",
      count: changes.filter((c) => c.kept).length,
    },
    { value: "problems", label: "Problems", count: problems.length },
  ]

  // "All" and one kind say the same thing twice.
  const filters = items.filter((i) => i.value === "all" || i.count > 0)

  const look = (on: boolean) => {
    lookAt(on ? { id: set.id, name: set.name } : null)
    fresh()
  }
  const canLook = open && !here && total > 0 && !!review
  const tools: ToolProps[] = [
    ...(open && may && !here && !set.origin
      ? [{ label: "Work in this set", out: !calm, onClick: () => work(set) }]
      : []),
    // Beside what changes, where there is an overview.
    ...(canLook && !overview
      ? [
          {
            label: looking ? "Back to live" : "Preview",
            icon: Eye,
            out: !calm,
            onClick: () => look(!looking),
          },
        ]
      : []),
    ...(open && may && total > 0
      ? [
          {
            label:
              reviewing.isPending || (going && !going.approves)
                ? progress("Reviewing…")
                : review
                  ? "Check again"
                  : "Review",
            hint: review
              ? `Compares with the live data and the rules once more.${
                  approval.asks.some((a) => a.given.length)
                    ? " Approvals stay unless something changed."
                    : ""
                }`
              : undefined,
            // Only while nothing goes on without it.
            out: !review || review.stale || reviewing.isPending || !!going,
            primary: !review || review.stale,
            disabled: reviewing.isPending || !!going,
            onClick: () => reviewing.mutate(),
          },
        ]
      : []),
    ...(!live && may && (!set.origin || approval.business)
      ? [
          {
            label: "Edit",
            icon: Pencil,
            out: !calm,
            onClick: () => setEditing(true),
          },
        ]
      : []),
    ...(open && may
      ? [{ label: "Close", out: !calm, onClick: () => setAsking("close") }]
      : []),
  ]
  const backs =
    (set.state === "submitted" || set.state === "approved") &&
    approval.may_send_back
  const verb = round?.verb ?? "Merge"
  const mergeable = open && merges && !waits && !!review?.ok && !going

  return (
    <DetailShell
      backTo="/change-sets"
      backLabel="Change sets"
      title={set.name}
      actions={
        <>
          <UndoButton set={set} hidden={data.hidden > 0} />
          {tools
            .filter((t) => t.out)
            .map((t) => (
              <Tool key={t.label} {...t} />
            ))}
          {set.state === "open" && may && waits && review?.ok && (
            <Button
              size="sm"
              disabled={step.isPending}
              onClick={() =>
                approval.missing.length
                  ? setAsking("submit")
                  : step.mutate({ path: "submit" })
              }
            >
              {step.isPending ? "Submitting…" : "Submit for approval"}
            </Button>
          )}
          {backs && waits && !gave && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setAsking("send-back")}
            >
              Send back
            </Button>
          )}
          {gave && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setAsking("withdraw")}
            >
              Withdraw approval
            </Button>
          )}
          {waits && set.state !== "open" && open && approves && (
            <GatedButton
              label={decides ? "Approve technical part" : "Approve"}
              busy="Approving…"
              blocked={
                approval.blocked ||
                (review ? "" : "It has to be reviewed again first.")
              }
              pending={
                !!going?.approves ||
                (step.isPending && step.variables.path === "approve")
              }
              onClick={() =>
                step.mutate({
                  path: "approve",
                  body: { token: review?.token },
                })
              }
            />
          )}
          {waits && set.state !== "open" && open && decides && (
            <GatedButton
              label={approves ? "Approve for the business" : "Approve"}
              blocked={
                approval.business_blocked ||
                (review && !review.stale
                  ? ""
                  : "It has to be reviewed again first.")
              }
              onClick={() => setAsking("decide")}
            />
          )}
          {mergeable && (
            <GatedButton
              label={early ? `${verb} from ${starts}` : verb}
              blocked={
                stopped
                  ? "A rule that blocks merging would newly fail"
                  : early
                    ? `Planned for ${planned}. To merge it before that, see More.`
                    : ""
              }
              onClick={() => setAsking(approval.outside ? "outside" : "merge")}
            />
          )}
          {set.state === "closed" && may && (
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
      }
      more={
        <>
          {tools
            .filter((t) => !t.out)
            .map((t) => (
              <Hinted key={t.label} hint={t.hint} side="left">
                <DropdownMenuItem disabled={t.disabled} onSelect={t.onClick}>
                  {t.label}
                </DropdownMenuItem>
              </Hinted>
            ))}
          {backs && (!waits || gave) && (
            <DropdownMenuItem onSelect={() => setAsking("send-back")}>
              Send back…
            </DropdownMenuItem>
          )}
          {mergeable && early && !stopped && (
            <DropdownMenuItem onSelect={() => setAsking("outside")}>
              {verb} before the planned time…
            </DropdownMenuItem>
          )}
          {open && merges && review?.ok && mayPast && (
            <DropdownMenuItem onSelect={() => setAsking("past-rule")}>
              {waits
                ? `${round?.verb ?? "Merge"} without approval, past the rule…`
                : `${round?.verb ?? "Merge"} past the rule…`}
            </DropdownMenuItem>
          )}
          {open &&
            merges &&
            review?.ok &&
            waits &&
            !stopped &&
            canDo("changeset", "merge_unapproved") && (
              <DropdownMenuItem onSelect={() => setAsking("unapproved")}>
                {round?.verb ?? "Merge"} without approval…
              </DropdownMenuItem>
            )}
          <DropdownMenuItem asChild>
            <a href={`/api/change-sets/${set.id}/report/`} download>
              Report (PDF)
            </a>
          </DropdownMenuItem>
        </>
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
              {set.undone_at ? (
                <>
                  Undone by <By name={set.undone_by_username} />{" "}
                  <TimeCell iso={set.undone_at} />
                </>
              ) : live && lastRound ? (
                <>
                  Merged again by{" "}
                  <By name={lastRound.by} id={lastRound.by_id} />{" "}
                  <TimeCell iso={lastRound.at} />
                </>
              ) : live && set.merged_at ? (
                <>
                  {approvedBy && <>Approved by {approvedBy} · </>}
                  {set.origin ? "Done" : "Merged"} by{" "}
                  <By name={set.merged_by_username} />{" "}
                  <TimeCell iso={set.merged_at} />
                </>
              ) : (
                <>
                  {set.proposer
                    ? `Proposed by ${proposerText(set.proposer)}, for `
                    : "By "}
                  <By name={set.created_by_username} />
                </>
              )}
              {open && set.approved_at ? (
                <>
                  {" · Approved by "}
                  {approvedBy ?? "somebody"} <TimeCell iso={set.approved_at} />
                </>
              ) : (
                open &&
                set.submitted_at && (
                  <>
                    {" · Submitted by "}
                    <By name={set.submitted_by_username} />{" "}
                    <TimeCell iso={set.submitted_at} />
                  </>
                )
              )}
              {open && review && !review.stale && (
                <>
                  {" · Reviewed "}
                  <TimeCell iso={review.at} />
                </>
              )}
              {data.outdated && !going && (
                <span className="text-amber-700 dark:text-amber-400">
                  {" · Changed since the review"}
                </span>
              )}
            </span>
          }
        />
      }
      tabs={[
        ...(overview ? [{ value: "overview", label: "Overview" }] : []),
        { value: "changes", label: "Changes", count: total },
        { value: "activity", label: "Activity" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      {overview && (
        <DetailTab value="overview">
          <LastWord set={set} event={events.at(0)} />
          <ChangeSetOverview
            set={set}
            data={data}
            looking={looking}
            onLook={canLook ? look : undefined}
            onActivity={() => setTab("activity")}
          />
        </DetailTab>
      )}
      <DetailTab value="changes">
        {!overview && <LastWord set={set} event={events.at(0)} />}
        {!overview && approval.asks.length > 0 && (
          <div className="mb-4">
            <ApprovalsTable asks={approval.asks} state={set.state} />
          </div>
        )}
        <UndoWord set={set} changes={changes} />
        {total === 0 ? (
          <EmptyState title="No changes yet.">
            {here
              ? "Add, edit or delete on any page. It is collected here."
              : "Work in this set, and what you save on any page is collected here."}
          </EmptyState>
        ) : (
          <div className="grid gap-3">
            {hasRuleNews(rules) && <RuleCheckTable checks={rules} />}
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
                  {data.hidden} more you can’t see, so you can’t review, approve
                  or merge this set.
                </span>
              )}
              {open && approval.later && (
                <span className="text-[13px] text-muted-foreground">
                  Review it to see which approvals it needs.
                </span>
              )}
              {open && <AlsoIn set={set} others={data.others} />}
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
                  settle={
                    mayTake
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
      <DetailTab value="activity">
        <ChangeSetActivityList id={set.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="planning.changeset" objectId={set.id} />
      </DetailTab>
      {editing && (
        <ChangeSetDialog
          set={set}
          plan={overview || approval.required}
          onOpenChange={setEditing}
        />
      )}
      {asking === "submit" && (
        <ChangeSetDialog
          set={set}
          plan
          needed={approval.missing}
          then={{
            label: "Submit for approval",
            pending: "Submitting…",
            // A refusal is told by the step itself.
            run: () => step.mutateAsync({ path: "submit" }).catch(() => null),
          }}
          onOpenChange={(o) => !o && setAsking(null)}
        />
      )}
      {asking === "decide" && (
        <DecideDialog
          set={set}
          data={data}
          pending={step.isPending}
          onConfirm={(comment) =>
            step.mutate({
              path: "approve-business",
              body: { token: review?.token, plan: approval.plan, comment },
            })
          }
          onClose={() => setAsking(null)}
        />
      )}
      {asking === "outside" && (
        <ReasonDialog
          title={`${plain} outside the planned time`}
          label="Reason"
          note={`It is approved for ${planned}. Everybody who can approve is told.`}
          confirmLabel={`${round?.verb ?? "Merge"} now`}
          pendingLabel={merged}
          pending={merging.isPending}
          onConfirm={(outside_window) => merging.mutate({ outside_window })}
          onClose={() => setAsking(null)}
        />
      )}
      <ConfirmDialog
        open={asking === "merge"}
        onOpenChange={(o) => !o && setAsking(null)}
        title={round?.title ?? `Merge ${set.name}?`}
        description={
          round
            ? data.in_words.map((s) => (
                <span key={s} className="block">
                  {s}
                </span>
              ))
            : `${countsText(set.counts)}. All of it goes live now, in one step.`
        }
        confirmLabel={round?.verb ?? "Merge"}
        pendingLabel={merged}
        destructive={!!round && set.counts.delete > 0}
        pending={merging.isPending}
        onConfirm={() => merging.mutate({})}
      />
      {asking === "send-back" && (
        <ReasonDialog
          title={`Send back ${set.name}`}
          label="What has to change"
          confirmLabel="Send back"
          pendingLabel="Sending…"
          pending={step.isPending}
          onConfirm={(comment) =>
            step.mutate({ path: "send-back", body: { comment } })
          }
          onClose={() => setAsking(null)}
        />
      )}
      {asking === "withdraw" && (
        <ReasonDialog
          title={`Withdraw your approval of ${set.name}?`}
          label="Reason"
          optional
          note={
            [...approvers.values()].some((by) => by !== me.id)
              ? "It waits for approval again. What others approved stays."
              : "It waits for approval again."
          }
          confirmLabel="Withdraw approval"
          pendingLabel="Withdrawing…"
          pending={step.isPending}
          onConfirm={(comment) =>
            step.mutate({ path: "withdraw-approval", body: { comment } })
          }
          onClose={() => setAsking(null)}
        />
      )}
      {asking === "unapproved" && (
        <ReasonDialog
          title={`${plain} without approval`}
          label="Reason"
          note="It goes in the change log, and everybody who can approve is told."
          confirmLabel={`${round?.verb ?? "Merge"} without approval`}
          pendingLabel={merged}
          pending={merging.isPending}
          onConfirm={(reason) => merging.mutate({ reason })}
          onClose={() => setAsking(null)}
        />
      )}
      {asking === "past-rule" && (
        <ReasonDialog
          title={`${plain} past the rule`}
          label="Reason"
          note={
            waits
              ? "It goes in the change log, and everybody who can approve is told that nobody did."
              : "It goes in the change log and on the set, and everybody who can approve is told."
          }
          confirmLabel={`${round?.verb ?? "Merge"} anyway`}
          pendingLabel={merged}
          pending={merging.isPending}
          onConfirm={(why) =>
            merging.mutate({
              past_rule: why,
              reason: waits ? why : undefined,
              outside_window: approval.outside ? why : undefined,
            })
          }
          onClose={() => setAsking(null)}
        />
      )}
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
  settle,
  pending,
}: {
  c: ChangeSetChange
  settle?: Settle
  pending: boolean
}) {
  if (c.kind === "delete" && (c.conflicts.length || c.kept || c.errors.length))
    return (
      <div className="whitespace-normal">
        <KeepOrDelete c={c} settle={settle} pending={pending} />
      </div>
    )
  const conflict = new Map(c.conflicts.map((x) => [x.field, x]))
  const isNew = isBorn(c)
  const value = (v: string, className: string) =>
    v ? (
      <span className={className}>{v}</span>
    ) : (
      <span className="text-muted-foreground">Empty</span>
    )
  const columns: SimpleColumn<PlanningChangeLine>[] = [
    { id: "field", header: "Field", cell: (d) => d.label },
    ...(isNew
      ? []
      : [
          {
            id: "live",
            header: "Before",
            cell: (d: PlanningChangeLine) => {
              const x: ChangeSetConflict | undefined = conflict.get(d.field)
              return (
                <span className="flex items-center gap-2">
                  {value(x ? x.live : d.from, DIFF_OLD)}
                  {x && <Badge variant="warning">Was {x.was || "empty"}</Badge>}
                </span>
              )
            },
          },
        ]),
    {
      id: "to",
      header: "After",
      flex: true,
      cell: (d) => value(d.to, DIFF_NEW),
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
              ) : c.display.length > 1 && !d.left_out ? (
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
        {[also(c), ...c.notes, "Added by "].filter(Boolean).join(" · ")}
        <By name={c.added_by} />
      </p>
    </div>
  )
}

/** Who did a step, by username or, for a kept name, by id. */
function By({ name, id }: { name: string | null; id?: number | null }) {
  if (!name) return <>somebody</>
  return (
    <PersonLink
      name={name}
      id={id}
      username={id === undefined ? name : undefined}
    />
  )
}
