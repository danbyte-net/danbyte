import { useEffect } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import {
  Link,
  Navigate,
  useRouter,
  useRouterState,
} from "@tanstack/react-router"
import { toast } from "sonner"

import { api, ApiError } from "@/lib/api"
import type { ChangeSet } from "@/lib/api"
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
import { isFormPage } from "@/lib/change-set-request"
import { Button } from "@/components/ui/button"
import {
  changeCount,
  invalidateChangeSets,
  isLive,
  useWorkIn,
} from "@/components/change-sets/parts"
import { usePageMode } from "@/components/change-sets/page-mode"

/**
 * The one sign that this tab does not write live (#582): a line under the top
 * bar on every page, naming the change set. On a page whose saves a set can't
 * take it says that instead, before anybody fills in a form.
 */
export function ChangeSetLine() {
  const set = useWorkingSet()
  const work = useWorkIn()
  const qc = useQueryClient()
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const mode = usePageMode(pathname)
  const id = set?.id

  const detail = useQuery({
    queryKey: ["change-set", id],
    queryFn: () => api<ChangeSet>(`/api/change-sets/${id}/`),
    enabled: !!id,
  })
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
    queryFn: () => api<{ types: string[] }>("/api/change-sets/types/"),
    enabled: !!id,
    staleTime: Infinity,
  })
  useEffect(() => {
    if (types.data) setCollectable(types.data.types)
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

  if (!set) return null
  const own = pathname.startsWith(`/change-sets/${set.id}`)
  const n = detail.data ? changeCount(detail.data) : null
  const name = (
    <Link
      to="/change-sets/$id"
      params={{ id: set.id }}
      className="font-medium text-foreground hover:underline"
    >
      {set.name}
    </Link>
  )
  return (
    <div
      role="status"
      className="flex h-9 shrink-0 items-center gap-3 border-b border-amber-500/40 bg-amber-500/10 px-4 text-[13px] whitespace-nowrap text-amber-900 lg:px-6 dark:text-amber-200"
    >
      <span className="min-w-0 truncate">
        {mode === "blocked" ? (
          <>
            This page can’t save to {name}. Leave the set to make changes here.
          </>
        ) : (
          <>Not live yet: your changes are saved in {name}</>
        )}
      </span>
      {n !== null && (
        <span className="num text-xs opacity-80">
          {n} {n === 1 ? "change" : "changes"}
          {state === "approved" && " · Approved, and any change withdraws that"}
          {state === "submitted" &&
            " · Waiting for approval, and any change takes it back"}
        </span>
      )}
      <span className="ml-auto flex items-center gap-1">
        {!own && (
          <Button variant="ghost" size="sm" className="h-7" asChild>
            <Link to="/change-sets/$id" params={{ id: set.id }}>
              Review
            </Link>
          </Button>
        )}
        <Button
          variant="ghost"
          size="sm"
          className="h-7"
          onClick={() => work(null)}
        >
          Leave
        </Button>
      </span>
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
