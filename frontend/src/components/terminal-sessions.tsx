import { Suspense, useEffect, useState } from "react"
import { ClientOnly } from "@tanstack/react-router"
import { TerminalSquare, X } from "lucide-react"

import { useDateFormat } from "@/lib/datetime"
import { lazyChunk } from "@/lib/lazy-chunk"
import {
  closeAllTerminals,
  closeTerminal,
  isOpen,
  savedTerminals,
  showTerminal,
  terminalsAreOf,
  useTerminals,
} from "@/lib/terminal-sessions"
import type { TerminalSession } from "@/lib/terminal-sessions"
import { useMe } from "@/lib/use-me"
import { ConfirmDialog } from "@/components/confirm-dialog"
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

const TerminalDock = lazyChunk(() =>
  import("@/components/terminal-dock").then((m) => ({
    default: m.TerminalDock,
  }))
)

/** The terminals of this tab, over every page. Its code loads with the first
 * one, or on a page that had some before it was reloaded. */
export function Terminals() {
  const { me } = useMe()
  return (
    <ClientOnly>
      {me.id != null && (
        <TerminalsOf person={me.id} off={me.ssh_terminal_enabled === false} />
      )}
    </ClientOnly>
  )
}

function TerminalsOf({ person, off }: { person: number; off: boolean }) {
  const { sessions } = useTerminals()
  const [before] = useState(() => savedTerminals().length > 0)
  useEffect(() => terminalsAreOf(person), [person])
  if ((!before || off) && !sessions.length) return null
  return (
    <Suspense fallback={null}>
      <TerminalDock person={person} />
    </Suspense>
  )
}

/** The current time, again every `ms`. */
export function useNow(ms: number | null): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (ms === null) return
    setNow(Date.now())
    const t = window.setInterval(() => setNow(Date.now()), ms)
    return () => window.clearInterval(t)
  }, [ms])
  return now
}

/** In the top bar while there are terminals: how many, and the way back. */
export function TerminalsButton() {
  const { me } = useMe()
  const { sessions } = useTerminals()
  const [open, setOpen] = useState(false)
  const [asking, setAsking] = useState(false)
  if (!sessions.length) return null
  const live = sessions.filter(isOpen).length
  if (!live && me.ssh_terminal_enabled === false) return null
  const news = sessions.some((s) => s.unread || s.warning)
  const label = live === 1 ? "1 open terminal" : `${live} open terminals`
  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <Tooltip>
          <TooltipTrigger asChild>
            <PopoverTrigger asChild>
              <Button
                variant="outline"
                size="sm"
                aria-label={news ? `${label}, new output` : label}
              >
                <TerminalSquare className="h-4 w-4" />
                <span className="num">{live}</span>
                {news && (
                  <span
                    aria-hidden
                    className="size-1.5 rounded-full bg-primary"
                  />
                )}
              </Button>
            </PopoverTrigger>
          </TooltipTrigger>
          <TooltipContent>{label}</TooltipContent>
        </Tooltip>
        <PopoverContent align="end" className="w-96 gap-0 p-1">
          <ul>
            {sessions.map((s) => (
              <Row key={s.id} session={s} onShow={() => setOpen(false)} />
            ))}
          </ul>
          {sessions.length > 1 && (
            <div className="mt-1 flex justify-end border-t border-border p-1 pt-2">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setOpen(false)
                  if (live) setAsking(true)
                  else closeAllTerminals()
                }}
              >
                {live ? "End all" : "Clear"}
              </Button>
            </div>
          )}
        </PopoverContent>
      </Popover>
      <ConfirmDialog
        open={asking}
        onOpenChange={setAsking}
        title={`End ${live === 1 ? "1 session" : `${live} sessions`}?`}
        description="What runs in them stops."
        confirmLabel="End all"
        onConfirm={() => {
          closeAllTerminals()
          setAsking(false)
        }}
      />
    </>
  )
}

function Row({
  session: s,
  onShow,
}: {
  session: TerminalSession
  onShow: () => void
}) {
  const { formatTime } = useDateFormat()
  return (
    <li className="flex items-center gap-1 rounded-md hover:bg-muted/60">
      <button
        type="button"
        className="min-w-0 flex-1 rounded-md px-2 py-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
        onClick={() => {
          showTerminal(s.id)
          onShow()
        }}
      >
        <span className="flex items-center gap-2 text-sm">
          <span className="truncate font-medium">{s.host.name}</span>
          <span className="truncate text-xs text-muted-foreground">
            {s.login && s.login !== s.username
              ? `${s.login} (${s.username})`
              : s.username}
          </span>
          <State session={s} />
        </span>
        <span className="block truncate text-xs text-muted-foreground">
          {[
            s.tenant.name,
            s.site,
            `since ${formatTime(new Date(s.started).toISOString())}`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </button>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            variant="ghost"
            size="icon-sm"
            className="mr-1 shrink-0"
            aria-label={`${isOpen(s) ? "End" : "Remove"} ${s.host.name}`}
            onClick={() => closeTerminal(s.id)}
          >
            <X />
          </Button>
        </TooltipTrigger>
        <TooltipContent>{isOpen(s) ? "End session" : "Remove"}</TooltipContent>
      </Tooltip>
    </li>
  )
}

function State({ session: s }: { session: TerminalSession }) {
  const badge =
    s.phase === "ended"
      ? (["secondary", "Ended"] as const)
      : s.phase === "lost"
        ? (["warning", "Reconnecting…"] as const)
        : s.warning
          ? (["warning", "Ends soon"] as const)
          : s.unread
            ? (["info", "New output"] as const)
            : null
  return (
    badge && (
      <Badge variant={badge[0]} className="ml-auto shrink-0">
        {badge[1]}
      </Badge>
    )
  )
}
