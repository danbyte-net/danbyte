import { useEffect } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Navigate, useRouter, useRouterState } from "@tanstack/react-router"
import { toast } from "sonner"

import { api, ApiError } from "@/lib/api"
import {
  CHANGE_SET_TOAST,
  landed,
  landingChange,
  lookAt,
  madeBy,
  newPage,
  onChangeSetEvents,
  setCollectable,
  setMade,
  showLiveData,
  useSetMarks,
  useView,
  useViewState,
  useWorkingSet,
} from "@/lib/change-set"
import type { WriteRules } from "@/lib/change-set"
import { NOT_A_FILE, isFormPage } from "@/lib/change-set-request"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { EmptyState } from "@/components/empty-state"
import { Button } from "@/components/ui/button"
import {
  invalidateChangeSets,
  isData,
  isLive,
  useFreshPages,
  useWorkIn,
} from "@/components/change-sets/parts"
import { useWorkingSetDetail } from "@/components/change-sets/change-set-button"
import { usePageMode } from "@/components/change-sets/page-mode"

/**
 * What working in a change set needs on every page (#582): its toasts, its new
 * objects and the way back to live. The top bar's chip names the set. Drawn
 * only on a page whose saves a set can't take: a line that says so before
 * anybody fills in a form.
 */
export function ChangeSetLine() {
  const set = useWorkingSet()
  const work = useWorkIn()
  const { canDo } = useMe()
  const qc = useQueryClient()
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const mode = usePageMode(pathname)
  const id = set?.id
  const view = useView()
  const { partLive, behind } = useViewState()
  const shownId = view?.id ?? id
  useEffect(() => newPage(), [pathname])

  const detail = useWorkingSetDetail(id)
  const touched = useQuery({
    queryKey: ["change-set", shownId, "touched"],
    queryFn: () =>
      api<{
        new: Record<string, string>
        edited: Record<string, string>
        deleted: string[]
      }>(`/api/change-sets/${shownId}/touched/`),
    enabled: !!shownId,
  })
  useEffect(() => {
    if (!touched.data || !shownId) return
    const { new: added, edited, deleted } = touched.data
    setMade(shownId, added, edited, deleted)
  }, [touched.data, shownId, view])
  const types = useQuery({
    queryKey: ["change-set-types"],
    queryFn: () =>
      api<{
        types: string[]
        refused: Record<string, string>
        writes: WriteRules
      }>("/api/change-sets/types/"),
    enabled: !!id,
    staleTime: Infinity,
  })
  useEffect(() => {
    if (types.data) {
      const { types: takes, refused, writes } = types.data
      setCollectable(takes, refused, writes)
    }
  }, [types.data])

  // Each collected write makes the set's page, the counts and every picker
  // stale. One toast, whatever the page would have said.
  useEffect(() => {
    onChangeSetEvents({
      collected: (where) => {
        toast.success(
          `${where.change ? "Added to" : "Taken out of"} ${where.name}`,
          {
            id: CHANGE_SET_TOAST,
            description:
              where.withdrawn === "approved"
                ? "The approval was withdrawn. Submit it again."
                : where.withdrawn
                  ? "It no longer waits for approval. Submit it again."
                  : undefined,
          }
        )
        // On live pages nothing changed: only stale for the next form. A
        // page that shows the set is read again - after the form has put the
        // save's own answer in the cache, which counts nothing around it.
        window.setTimeout(
          () =>
            void qc.invalidateQueries({
              refetchType: view ? "active" : "none",
              predicate: isData,
            }),
          view ? 50 : 0
        )
        invalidateChangeSets(qc)
      },
      gone: () => void qc.invalidateQueries({ queryKey: ["change-set", id] }),
    })
    return () => onChangeSetEvents(null)
  }, [qc, id, view])

  // A form's lists hold the set's new objects; a list page on live data may
  // read the same key. So nothing read on one side is used on the other.
  const router = useRouter()
  useEffect(() => {
    if (!id || view) return
    return router.subscribe("onBeforeNavigate", ({ toLocation }) => {
      qc.removeQueries({ predicate: (q) => holdsNew(q.state.data) })
      if (isFormPage(toLocation.pathname))
        void qc.invalidateQueries({ refetchType: "none", predicate: isList })
    })
  }, [router, qc, id, view])

  // A file does not say that what is in it isn't live.
  useEffect(() => {
    if (!view) return
    const stop = (e: MouseEvent) => {
      const a = (e.target as Element | null)?.closest?.("a[href]")
      const href = a?.getAttribute("href") ?? ""
      if (!href.startsWith("/api/") || (a as HTMLAnchorElement).target) return
      e.preventDefault()
      e.stopPropagation()
      toast.error(NOT_A_FILE)
    }
    document.addEventListener("click", stop, true)
    return () => document.removeEventListener("click", stop, true)
  }, [view])

  // Only looking, and it is over: merged, closed or another tenant.
  const refresh = useFreshPages()
  const looked = useWorkingSetDetail(view?.readOnly ? view.id : undefined)
  const over =
    !!view?.readOnly &&
    ((looked.data && !isLive(looked.data.state)) ||
      (looked.error instanceof ApiError &&
        [403, 404].includes(looked.error.status)))
  useEffect(() => {
    if (!over) return
    toast.info(`No longer looking at ${view?.name}. This is live data again.`)
    lookAt(null)
    refresh()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [over])

  const reviewing = useMutation({
    mutationFn: () =>
      api(`/api/change-sets/${view?.id}/review/`, { method: "POST" }),
    onSuccess: refresh,
    onError: (e) => apiErrorToast(e),
  })

  // Merged or closed elsewhere, or another tenant now: back to live, said.
  const state = detail.data?.state
  const missing =
    detail.error instanceof ApiError && [403, 404].includes(detail.error.status)
  useEffect(() => {
    if (!set) return
    if (missing || (state && !isLive(state))) {
      work(null)
      toast.info(`No longer working in ${set.name}. Saves are live again.`)
    }
    // `work` is new every render; the state is what matters.
  }, [set, state, missing])

  const own = pathname.startsWith("/change-sets/")
  if (view && !own && (behind || partLive))
    return (
      <Line
        action={
          behind &&
          canDo("changeset", "change") && (
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto h-7"
              disabled={reviewing.isPending}
              onClick={() => reviewing.mutate()}
            >
              {reviewing.isPending ? "Reviewing…" : "Review again"}
            </Button>
          )
        }
      >
        {behind
          ? `${view.name} changed since its last review. This is how it was then`
          : "Some of this page shows live data"}
      </Line>
    )
  if (!set || mode !== "blocked") return null
  return (
    <Line
      action={
        <Button
          variant="ghost"
          size="sm"
          className="ml-auto h-7"
          onClick={() => work(null)}
        >
          Leave change set
        </Button>
      }
    >
      This page can’t save to {set.name}
    </Line>
  )
}

function Line({
  action,
  children,
}: {
  action?: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <div
      role="status"
      className="flex h-9 shrink-0 items-center gap-3 border-b border-border bg-muted/40 px-4 text-[13px] whitespace-nowrap lg:px-6"
    >
      <span className="min-w-0 truncate">{children}</span>
      {action}
    </div>
  )
}

/** A list answer with an object only the set has. */
function holdsNew(data: unknown): boolean {
  const rows = Array.isArray(data)
    ? data
    : (data as { results?: unknown } | null | undefined)?.results
  return (
    Array.isArray(rows) &&
    rows.some((r) => (r as { in_change_set?: boolean } | null)?.in_change_set)
  )
}

const isList = (q: { state: { data: unknown } }) => {
  const data = q.state.data as { results?: unknown } | unknown[] | undefined
  return Array.isArray(data) || Array.isArray(data?.results)
}

/**
 * An object a set makes has no page yet. Forms open the new object's page after
 * a save; that goes to the change instead of a "not found". Its edit form does
 * exist: the server answers it with the set's changes in place.
 */
export function ChangeSetGuard({ children }: { children: React.ReactNode }) {
  const set = useWorkingSet()
  const view = useView()
  const markOf = useSetMarks()
  const refresh = useFreshPages()
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const m = /^\/[a-z-]+\/([0-9a-f-]{36})\/?$/i.exec(pathname)
  const onSet = pathname.startsWith("/change-sets/")
  const change =
    set && !view && !onSet && !isFormPage(pathname)
      ? ((m && madeBy(m[1])) ?? landingChange())
      : null
  useEffect(() => {
    // A page that shows the set has the new object: nothing to go to.
    if (onSet || view) landed()
  }, [onSet, view, pathname])
  if (view && m && !onSet && markOf(m[1]) === "deleted")
    return (
      <EmptyState title={`Deleted in ${view.name}`} className="m-6">
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            if (view.readOnly) lookAt(null)
            else showLiveData(true)
            refresh()
          }}
        >
          Show live data
        </Button>
      </EmptyState>
    )
  if (set && change)
    return (
      <Navigate
        to="/change-sets/$id"
        params={{ id: set.id }}
        search={{ change }}
        replace
      />
    )
  return children
}
