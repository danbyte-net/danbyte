import { useRef, useState } from "react"
import { Link } from "@tanstack/react-router"
import { Bell } from "lucide-react"

import { useWaitingSets } from "@/lib/change-set-waiting"
import { useMarkRead, useNotifications } from "@/lib/use-notifications"
import { Loading } from "@/components/loading"
import {
  NotificationRow,
  useOpenNotification,
} from "@/components/notification-row"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/**
 * The topbar bell: task assignments, team-queue arrivals, comments and
 * @mentions land here the moment they happen (emails are the opt-out channel;
 * the bell always hears). "See all" opens the Inbox, which has the older ones.
 */
export function NotificationBell() {
  const q = useNotifications()
  const waiting = useWaitingSets()
  const unread = q.data?.unread ?? 0
  const rows = q.data?.results ?? []
  const markRead = useMarkRead()
  const bell = useRef<HTMLButtonElement>(null)
  const { open, question } = useOpenNotification(bell)
  const [shown, setShown] = useState(false)
  const close = () => setShown(false)

  return (
    <>
      <Popover open={shown} onOpenChange={setShown}>
        <Tooltip>
          <TooltipTrigger asChild>
            <PopoverTrigger asChild>
              <Button
                ref={bell}
                variant="ghost"
                size="icon"
                className="relative"
                aria-label="Notifications"
              >
                <Bell className="h-4 w-4" />
                {unread > 0 && (
                  <span className="num absolute top-1 right-1 flex h-3.5 min-w-3.5 items-center justify-center rounded-full bg-primary px-0.5 text-[9px] font-semibold text-primary-foreground">
                    {unread > 9 ? "9+" : unread}
                  </span>
                )}
              </Button>
            </PopoverTrigger>
          </TooltipTrigger>
          <TooltipContent side="bottom" variant="panel">
            Notifications
          </TooltipContent>
        </Tooltip>
        <PopoverContent align="end" className="w-96 gap-0 p-0">
          <div className="flex items-center justify-between border-b border-border px-3 py-2">
            <span className="text-[12px] font-semibold">Notifications</span>
            {unread > 0 && (
              <button
                type="button"
                className="text-[11px] text-muted-foreground hover:text-foreground"
                onClick={() => markRead.mutate({ all: true })}
              >
                Mark all read
              </button>
            )}
          </div>
          {waiting.count > 0 && (
            <Link
              to="/change-sets"
              search={{ view: "waiting" } as never}
              onClick={close}
              className="flex items-center justify-between border-b border-border px-3 py-2 text-[12.5px] font-medium hover:bg-muted/60"
            >
              Change sets waiting for you
              <Badge variant="warning">{waiting.count}</Badge>
            </Link>
          )}
          <div className="max-h-96 overflow-y-auto">
            {q.isPending && <Loading />}
            {!q.data && q.isError && (
              <div className="p-3">
                <QueryError error={q.error} />
              </div>
            )}
            {q.data && rows.length === 0 && (
              <p className="px-3 py-8 text-center text-[12px] text-muted-foreground">
                Nothing yet - task assignments, comments and @mentions land
                here.
              </p>
            )}
            {rows.map((n) => (
              <NotificationRow
                key={n.id}
                n={n}
                onOpen={() => {
                  if (n.url) close()
                  open(n)
                }}
              />
            ))}
          </div>
          <div className="border-t border-border p-2">
            <Button
              asChild
              variant="secondary"
              size="sm"
              className="w-full"
              onClick={close}
            >
              <Link to="/notifications">See all</Link>
            </Button>
          </div>
        </PopoverContent>
      </Popover>
      {question}
    </>
  )
}
