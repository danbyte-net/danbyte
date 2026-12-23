import { useEffect, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { BookOpen, ChevronDown, ChevronRight, Rocket, X } from "lucide-react"

import { api } from "@/lib/api"
import type { Checklist, ChecklistItem } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { docsUrl } from "@/lib/docs"
import { GETTING_STARTED_EVENT, openSetupWizard } from "@/lib/setup-events"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { IconTip } from "@/components/icon-tip"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

export const CHECKLIST_KEY = ["setup-checklist"] as const

/** How many open items the dashboard card shows before "Show all". */
export const CARD_ITEMS = 3

export function useChecklist(enabled = true) {
  return useQuery({
    queryKey: CHECKLIST_KEY,
    queryFn: () => api<Checklist>("/api/setup/checklist/"),
    enabled,
    staleTime: 60_000,
  })
}

/** Hide the list for this user (true) or show it again (false). */
export function useDismissChecklist() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (dismissed: boolean) =>
      api<Checklist>("/api/setup/checklist/dismiss/", {
        method: "POST",
        body: JSON.stringify({ dismissed }),
      }),
    onSuccess: (data) => qc.setQueryData(CHECKLIST_KEY, data),
    onError: (e) => apiErrorToast(e),
  })
}

/** Whether the dashboard card has anything to show. */
export function cardVisible(data: Checklist | undefined): boolean {
  return !!data && !data.dismissed && data.total > 0 && data.done < data.total
}

/** The items the card shows folded: the next few open ones. */
export function nextItems(items: ChecklistItem[], n = CARD_ITEMS) {
  return items.filter((i) => !i.done).slice(0, n)
}

/** What is left first, then what is done, each in its recommended order. */
export function openFirst(items: ChecklistItem[]) {
  return [...items.filter((i) => !i.done), ...items.filter((i) => i.done)]
}

/** One row per item: done mark, title and line, the link, then docs - docs
 * last, so it sits in one column whether or not a row has a link. */
export function ChecklistItems({
  items,
  onNavigate,
}: {
  items: ChecklistItem[]
  /** Called when a row's link is followed (closes a dialog). */
  onNavigate?: () => void
}) {
  return (
    <ul className="divide-y divide-border">
      {openFirst(items).map((item) => (
        <li key={item.id} className="flex items-center gap-3 py-2">
          {/* The shared checkbox, read only: done is worked out by the
              server, so it is shown, never clicked. */}
          <Checkbox
            checked={item.done}
            aria-label={item.done ? "Done" : "Not done"}
            aria-readonly
            tabIndex={-1}
            className="pointer-events-none"
          />
          <span className="min-w-0 flex-1">
            <span
              className={cn(
                "block truncate text-sm",
                item.done && "text-muted-foreground line-through"
              )}
            >
              {item.title}
            </span>
            {!item.done && (
              <span className="block truncate text-xs text-muted-foreground">
                {item.detail}
              </span>
            )}
          </span>
          {!item.done && (
            <Button size="sm" variant="outline" asChild>
              <Link
                to={item.to.split("#")[0] as never}
                hash={item.to.split("#").at(1)}
                onClick={onNavigate}
              >
                Open <ChevronRight className="size-3.5" />
              </Link>
            </Button>
          )}
          <IconTip label="Docs">
            <Button size="icon-sm" variant="ghost" asChild>
              <a href={docsUrl(item.docs)} target="_blank" rel="noreferrer">
                <BookOpen className="size-3.5" />
              </a>
            </Button>
          </IconTip>
        </li>
      ))}
    </ul>
  )
}

function Progress({ data }: { data: Checklist }) {
  const pct = data.total ? Math.round((data.done / data.total) * 100) : 0
  return (
    <div className="flex items-center gap-2">
      <Badge variant="secondary" className="whitespace-nowrap tabular-nums">
        {data.done} of {data.total}
      </Badge>
      <div
        className="h-1 w-24 overflow-hidden rounded-md bg-muted"
        role="progressbar"
        aria-valuenow={data.done}
        aria-valuemin={0}
        aria-valuemax={data.total}
        aria-label="Getting started"
      >
        <div className="h-full bg-primary" style={{ width: `${pct}%` }} />
      </div>
    </div>
  )
}

/** The home dashboard's card: progress, the next few items, Show all,
 * Dismiss. Renders nothing for a user with nothing to do. */
export function ChecklistCard() {
  const q = useChecklist()
  const dismiss = useDismissChecklist()
  const [all, setAll] = useState(false)
  const data = q.data
  if (!cardVisible(data) || !data) return null
  const shown = all ? data.items : nextItems(data.items)
  return (
    <section
      aria-labelledby="getting-started-title"
      className="rounded-lg border border-border bg-card px-4 py-3"
    >
      <div className="flex flex-wrap items-center gap-3">
        <h2
          id="getting-started-title"
          className="text-sm font-medium whitespace-nowrap"
        >
          Getting started
        </h2>
        <Progress data={data} />
        <div className="ml-auto flex items-center gap-1">
          <Button size="sm" variant="ghost" onClick={() => setAll((v) => !v)}>
            {all ? (
              <>
                Show less <ChevronDown className="size-3.5 rotate-180" />
              </>
            ) : (
              <>
                Show all <ChevronDown className="size-3.5" />
              </>
            )}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            disabled={dismiss.isPending}
            onClick={() => dismiss.mutate(true)}
          >
            <X className="size-3.5" />
            {dismiss.isPending ? "Dismissing…" : "Dismiss"}
          </Button>
        </div>
      </div>
      <ChecklistItems items={shown} />
    </section>
  )
}

/** The full list in a dialog, mounted once in the app shell. */
export function GettingStartedDialog() {
  const [open, setOpen] = useState(false)
  const q = useChecklist(open)
  const { mutate: restore } = useDismissChecklist()
  useEffect(() => {
    const h = () => {
      setOpen(true)
      restore(false)
    }
    window.addEventListener(GETTING_STARTED_EVENT, h)
    return () => window.removeEventListener(GETTING_STARTED_EVENT, h)
  }, [restore])
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent size="2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-3">
            Getting started
            {q.data && q.data.total > 0 && <Progress data={q.data} />}
          </DialogTitle>
        </DialogHeader>
        {q.isError ? (
          <QueryError error={q.error} />
        ) : !q.data ? (
          <Loading />
        ) : q.data.total === 0 ? (
          <p className="text-sm text-muted-foreground">Nothing to set up.</p>
        ) : (
          <ChecklistItems
            items={q.data.items}
            onNavigate={() => setOpen(false)}
          />
        )}
        <DialogFooter>
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setOpen(false)
              openSetupWizard()
            }}
          >
            <Rocket className="size-3.5" /> Run setup again
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
