import { useEffect, useState } from "react"
import { Maximize2, Minimize2, Minus, TerminalSquare } from "lucide-react"

import type { ConnectHost } from "@/lib/connect-host"
import { restoreTerminals, terminalClient } from "@/lib/terminal-client"
import {
  closeTerminal,
  isOpen,
  showTerminal,
  useTerminals,
} from "@/lib/terminal-sessions"
import type { TerminalSession } from "@/lib/terminal-sessions"
import { HostTerminalDialog } from "@/components/host-terminal-dialog"
import { useNow } from "@/components/terminal-sessions"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/** The terminal on the screen, over whatever page is open. */
export function TerminalDock({ person }: { person: number }) {
  const { sessions, shown } = useTerminals()
  const [again, setAgain] = useState<ConnectHost | null>(null)
  useEffect(() => restoreTerminals(person), [person])
  const session = sessions.find((s) => s.id === shown)
  return (
    <>
      {session && (
        <TerminalWindow
          key={session.id}
          session={session}
          onReconnect={() => {
            closeTerminal(session.id)
            setAgain(session.host)
          }}
        />
      )}
      {again && (
        <HostTerminalDialog
          host={again}
          open
          onOpenChange={(open) => !open && setAgain(null)}
        />
      )}
    </>
  )
}

function TerminalWindow({
  session,
  onReconnect,
}: {
  session: TerminalSession
  onReconnect: () => void
}) {
  const [maximized, setMaximized] = useState(false)
  // State, not a ref: the dialog draws its content a moment later.
  const [screen, setScreen] = useState<HTMLDivElement | null>(null)
  const open = isOpen(session)
  const minimise = () => showTerminal(null)
  // Ended and looked at: nothing to keep in the top bar.
  const leave = open ? minimise : () => closeTerminal(session.id)

  useEffect(
    () => (screen ? terminalClient(session.id)?.mount(screen) : undefined),
    [session.id, screen]
  )

  return (
    <Dialog open onOpenChange={(next) => !next && leave()}>
      <DialogContent
        showCloseButton={false}
        className={`${maximized ? "h-[94vh] w-[96vw] max-w-none!" : "h-[80vh] w-[92vw] sm:max-w-5xl"} flex flex-col`}
        // Escape is a key of the program in the terminal.
        onEscapeKeyDown={(e) => open && e.preventDefault()}
        onOpenAutoFocus={(e) => e.preventDefault()}
      >
        <DialogHeader className="flex-row items-center gap-3">
          <TerminalSquare className="h-4 w-4 shrink-0" />
          <DialogTitle className="min-w-0 truncate">
            {session.host.name}
          </DialogTitle>
          <DialogDescription className="min-w-0 truncate">
            {about(session)}
          </DialogDescription>
          <div className="ml-auto flex shrink-0 items-center gap-1">
            {open && (
              <IconButton label="Minimise" onClick={minimise}>
                <Minus />
              </IconButton>
            )}
            <IconButton
              label={maximized ? "Restore" : "Maximise"}
              onClick={() => {
                setMaximized((m) => !m)
                terminalClient(session.id)?.term.focus()
              }}
            >
              {maximized ? <Minimize2 /> : <Maximize2 />}
            </IconButton>
            <Button
              variant="outline"
              size="sm"
              onClick={() => closeTerminal(session.id)}
            >
              {open ? "End session" : "Close"}
            </Button>
          </div>
        </DialogHeader>
        <div
          ref={setScreen}
          className="min-h-0 w-full flex-1 overflow-hidden rounded-md border border-border bg-[#09090b] p-2"
        />
        <Status session={session} onReconnect={onReconnect} />
      </DialogContent>
    </Dialog>
  )
}

/** "ops (netadmin) · Acme · Aarhus". */
export function about(s: TerminalSession): string {
  const login =
    s.login && s.login !== s.username
      ? `${s.login} (${s.username})`
      : s.username
  return [login, s.tenant.name, s.site].filter(Boolean).join(" · ")
}

function Status({
  session: s,
  onReconnect,
}: {
  session: TerminalSession
  onReconnect: () => void
}) {
  const now = useNow(s.warning ? 1000 : null)
  const left = s.warning
    ? Math.max(0, Math.round((s.warning.at - now) / 1000))
    : 0
  const time = left > 90 ? `${Math.ceil(left / 60)} minutes` : `${left} seconds`
  return (
    <div
      role="status"
      className="flex h-7 items-center gap-2 text-xs text-muted-foreground"
    >
      {s.phase === "ended" ? (
        <>
          <Badge variant="secondary">Ended</Badge>
          <span className="truncate">{s.message}</span>
          <Button
            size="sm"
            variant="outline"
            className="ml-auto"
            onClick={onReconnect}
          >
            Reconnect
          </Button>
        </>
      ) : s.phase === "lost" ? (
        <>
          <Badge variant="warning">Reconnecting…</Badge>
          What you type now is not sent.
        </>
      ) : s.warning ? (
        <>
          <Badge variant="warning">Ends in {time}</Badge>
          {s.warning.why === "idle" ? (
            <>
              Nothing was typed for a while.
              <Button
                size="sm"
                variant="outline"
                className="ml-auto"
                onClick={() => terminalClient(s.id)?.stay()}
              >
                Stay connected
              </Button>
            </>
          ) : (
            "The session reaches its longest time."
          )}
        </>
      ) : (
        "Connected"
      )}
    </div>
  )
}

function IconButton({
  label,
  onClick,
  children,
}: {
  label: string
  onClick: () => void
  children: React.ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={onClick}
          aria-label={label}
        >
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}
