import { useEffect } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Navigate, useRouter, useRouterState } from "@tanstack/react-router"
import { toast } from "sonner"

import { api, ApiError } from "@/lib/api"
import {
  CHANGE_SET_TOAST,
  landed,
  landingChange,
  madeBy,
  onChangeSetEvents,
  setCollectable,
  setMade,
  useWorkingSet,
} from "@/lib/change-set"
import type { WriteRules } from "@/lib/change-set"
import { isFormPage } from "@/lib/change-set-request"
import { Button } from "@/components/ui/button"
import {
  invalidateChangeSets,
  isLive,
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
  const qc = useQueryClient()
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const mode = usePageMode(pathname)
  const id = set?.id

  const detail = useWorkingSetDetail(id)
  const touched = useQuery({
    queryKey: ["change-set", id, "touched"],
    queryFn: () =>
      api<{ new: Record<string, string> }>(`/api/change-sets/${id}/touched/`),
    enabled: !!id,
  })
  useEffect(() => {
    if (touched.data && id) setMade(id, touched.data.new)
  }, [touched.data, id])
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
        // Live data did not change: nothing on the page is fetched again,
        // only stale for the next form. The set's own screens are.
        void qc.invalidateQueries({ refetchType: "none" })
        invalidateChangeSets(qc)
      },
      gone: () => void qc.invalidateQueries({ queryKey: ["change-set", id] }),
    })
    return () => onChangeSetEvents(null)
  }, [qc, id])

  // A form's lists hold the set's new objects; a list page shows live data and
  // may read the same key. So nothing read on one side is used on the other.
  const router = useRouter()
  useEffect(() => {
    if (!id) return
    return router.subscribe("onBeforeNavigate", ({ toLocation }) => {
      qc.removeQueries({ predicate: (q) => holdsNew(q.state.data) })
      if (isFormPage(toLocation.pathname))
        void qc.invalidateQueries({ refetchType: "none", predicate: isList })
    })
  }, [router, qc, id])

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

  if (!set || mode !== "blocked") return null
  return (
    <div
      role="status"
      className="flex h-9 shrink-0 items-center gap-3 border-b border-border bg-muted/40 px-4 text-[13px] whitespace-nowrap lg:px-6"
    >
      <span className="min-w-0 truncate">
        This page can’t save to {set.name}
      </span>
      <Button
        variant="ghost"
        size="sm"
        className="ml-auto h-7"
        onClick={() => work(null)}
      >
        Leave change set
      </Button>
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
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const m = /^\/[a-z-]+\/([0-9a-f-]{36})\/?$/i.exec(pathname)
  const onSet = pathname.startsWith("/change-sets/")
  const change =
    set && !onSet && !isFormPage(pathname)
      ? ((m && madeBy(m[1])) ?? landingChange())
      : null
  useEffect(() => {
    if (onSet) landed()
  }, [onSet])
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
