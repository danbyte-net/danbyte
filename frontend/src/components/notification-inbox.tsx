import { useRef } from "react"

import type { AppNotification } from "@/lib/use-notifications"
import { useMarkRead, useNotifications } from "@/lib/use-notifications"
import { useUrlTab } from "@/lib/use-url-tab"
import { Button } from "@/components/ui/button"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import {
  NotificationRow,
  useOpenNotification,
} from "@/components/notification-row"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"

/** All notifications that are kept, newest first. */
export function NotificationInbox() {
  const q = useNotifications(true)
  const markRead = useMarkRead()
  const { open, question } = useOpenNotification()
  // In the address, so that going back finds the same list.
  const [show, setShow] = useUrlTab("all", "show", ["all", "unread"])
  const list = useRef<HTMLDivElement>(null)

  if (!q.data) return q.isError ? <QueryError error={q.error} /> : <Loading />

  const all = q.data.results
  const unread = all.filter((n) => !n.read_at)
  const rows = show === "unread" ? unread : all

  const onOpen = (n: AppNotification) => {
    // Without a page it only leaves the unread ones: the next row takes the focus.
    if (show === "unread" && !n.url) {
      const at = list.current?.children[rows.indexOf(n)]
      const next = at?.nextElementSibling ?? at?.previousElementSibling
      if (next instanceof HTMLElement) next.focus()
    }
    open(n)
  }

  return (
    <div className="space-y-3">
      <div className="flex min-h-8 items-center justify-between gap-4">
        <SegmentedTabs
          label="Which notifications"
          items={[
            { value: "all", label: "All", count: all.length },
            { value: "unread", label: "Unread", count: unread.length },
          ]}
          value={show}
          onValueChange={setShow}
        />
        <Button
          size="sm"
          variant="outline"
          disabled={unread.length === 0}
          onClick={() => markRead.mutate({ all: true })}
        >
          Mark all read
        </Button>
      </div>
      {rows.length > 0 ? (
        <div
          ref={list}
          className="overflow-hidden rounded-lg border border-border"
        >
          {rows.map((n) => (
            <NotificationRow key={n.id} n={n} onOpen={onOpen} wide />
          ))}
        </div>
      ) : all.length > 0 ? (
        <EmptyState title="Nothing unread." />
      ) : (
        <EmptyState title="No notifications yet.">
          Task assignments, comments, @mentions and changes that wait for you
          show up here.
        </EmptyState>
      )}
      {question}
    </div>
  )
}
