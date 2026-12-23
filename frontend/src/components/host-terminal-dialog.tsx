import { useEffect, useMemo, useRef, useState } from "react"
import type { ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { TerminalSquare, TriangleAlert } from "lucide-react"

import { apiAll } from "@/lib/api-all"
import { hostFilterParam, hostNoun } from "@/lib/connect-host"
import type { ConnectHost } from "@/lib/connect-host"
import { TerminalClient } from "@/lib/terminal-client"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Combobox } from "@/components/ui/combobox"

// The credentials endpoint never returns the secret - only enough to pick one.
interface SshCredentialRow {
  id: string
  name: string
  username: string
  kind: string
}

type Phase = "picking" | "connecting" | "error"

/**
 * A link to one tab of the host's own page: where its credentials live
 * (a device's Access tab, a VM's Monitoring tab) or its SSH host keys
 * (Certificates). Closes the dialog so the tab is visible.
 */
function HostTabLink({
  host,
  tab,
  onNavigate,
  children,
}: {
  host: ConnectHost
  tab: "credentials" | "certificates"
  onNavigate: () => void
  children: ReactNode
}) {
  if (host.kind === "device") {
    return (
      <Link
        to="/devices/$id"
        params={{ id: host.id }}
        search={{ tab: tab === "credentials" ? "access" : "certificates" }}
        className="link font-medium"
        onClick={onNavigate}
      >
        {children}
      </Link>
    )
  }
  return (
    <Link
      to="/virtual-machines/$id"
      params={{ id: host.id }}
      search={{ tab: tab === "credentials" ? "access" : "certificates" }}
      className="link font-medium"
      onClick={onNavigate}
    >
      {children}
    </Link>
  )
}

/**
 * Opens a browser terminal: which login, and whether an unknown host key is
 * accepted. The secret of a stored login never reaches the browser - its id is
 * sent and the server fetches it. Once connected the terminal is no longer this
 * dialog's: components/terminal-dock.tsx shows it, over any page.
 */
export function HostTerminalDialog({
  host,
  open,
  onOpenChange,
}: {
  host: ConnectHost
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const noun = hostNoun(host)
  const close = () => onOpenChange(false)
  const credsQ = useQuery({
    queryKey: ["device-credentials", host.id, "ssh"],
    queryFn: () =>
      apiAll<SshCredentialRow>(
        `/api/monitoring/device-credentials/?${hostFilterParam(host)}=${host.id}`
      ),
    enabled: open,
  })
  const sshCreds = useMemo(
    () =>
      (credsQ.data?.results ?? []).filter(
        (c) => c.kind === "ssh_password" || c.kind === "ssh_key"
      ),
    [credsQ.data]
  )

  const { me } = useMe()
  const [authMode, setAuthMode] = useState<"stored" | "mine">("stored")
  const [credentialId, setCredentialId] = useState("")
  const [myUsername, setMyUsername] = useState("")
  const [myPassword, setMyPassword] = useState("")
  const [phase, setPhase] = useState<Phase>("picking")
  const [message, setMessage] = useState("")
  const [canAcceptHost, setCanAcceptHost] = useState(false)

  // Default the "my login" username to the operator's own account, once.
  useEffect(() => {
    if (open && !myUsername && me.username) setMyUsername(me.username)
  }, [open, me.username, myUsername])

  // The one being opened, until it is there. Closing the dialog stops it.
  const opening = useRef<TerminalClient | null>(null)
  useEffect(() => {
    if (!open) {
      setPhase("picking")
      setMessage("")
      setCanAcceptHost(false)
      setMyPassword("")
    }
    return () => {
      opening.current?.dispose()
      opening.current = null
    }
  }, [open])

  const connect = async (acceptNew: boolean) => {
    const typed = authMode === "mine"
    if (typed ? !myUsername.trim() : !credentialId) return
    setPhase("connecting")
    setCanAcceptHost(false)
    const client = new TerminalClient()
    opening.current = client
    const got = await client.start(
      host,
      typed
        ? {
            query: { mode: "interactive" },
            typed: { username: myUsername.trim(), password: myPassword },
          }
        : { query: { credential: credentialId } },
      acceptNew,
      me.id ?? 0
    )
    if (opening.current !== client) return
    opening.current = null
    if (got.ok) {
      close()
      return
    }
    setPhase("error")
    setMessage(got.message)
    setCanAcceptHost(got.code === "hostkey_unknown")
  }
  const connecting = phase === "connecting"

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <TerminalSquare className="h-4 w-4" /> Terminal - {host.name}
          </DialogTitle>
          <DialogDescription>
            An SSH session to this {noun}, brokered by Danbyte. The credential's
            secret stays on the server.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {phase === "error" && (
            <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
              <span>
                {message}
                {canAcceptHost && (
                  <>
                    {" "}
                    <HostTabLink
                      host={host}
                      tab="certificates"
                      onNavigate={close}
                    >
                      SSH host keys
                    </HostTabLink>
                  </>
                )}
              </span>
            </div>
          )}
          {/* How to authenticate: a shared stored credential, or the
                operator's own login typed here (never stored). */}
          <div className="inline-flex rounded-md border border-border p-0.5 text-sm">
            <button
              type="button"
              onClick={() => setAuthMode("stored")}
              className={
                "rounded px-3 py-1 " +
                (authMode === "stored"
                  ? "bg-accent font-medium"
                  : "text-muted-foreground")
              }
            >
              Stored credential
            </button>
            <button
              type="button"
              onClick={() => setAuthMode("mine")}
              className={
                "rounded px-3 py-1 " +
                (authMode === "mine"
                  ? "bg-accent font-medium"
                  : "text-muted-foreground")
              }
            >
              My login
            </button>
          </div>

          {authMode === "stored" ? (
            <div className="space-y-2">
              <label className="text-sm font-medium">SSH credential</label>
              {credsQ.isLoading ? (
                <p className="text-sm text-muted-foreground">Loading…</p>
              ) : sshCreds.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  This {noun} has no stored SSH credential - add one on the{" "}
                  {noun}&apos;s{" "}
                  <HostTabLink host={host} tab="credentials" onNavigate={close}>
                    {host.kind === "device" ? "Logins tab" : "Credentials card"}
                  </HostTabLink>
                  , or use <span className="font-medium">My login</span> above.
                </p>
              ) : (
                <Combobox
                  aria-label="Credential"
                  value={credentialId || null}
                  onChange={(v) => setCredentialId(v ?? "")}
                  options={sshCreds.map((c) => ({
                    value: c.id,
                    label: c.username ? `${c.name} (${c.username})` : c.name,
                  }))}
                  placeholder="Choose a credential"
                  searchPlaceholder="Search credentials…"
                  emptyText="No credentials."
                />
              )}
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="text-sm font-medium">Username</label>
                <Input
                  aria-label="Username"
                  value={myUsername}
                  onChange={(e) => setMyUsername(e.target.value)}
                  autoComplete="off"
                />
              </div>
              <div className="space-y-1">
                <label className="text-sm font-medium">Password</label>
                <Input
                  aria-label="Password"
                  type="password"
                  value={myPassword}
                  onChange={(e) => setMyPassword(e.target.value)}
                  autoComplete="off"
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && myUsername.trim())
                      void connect(false)
                  }}
                />
              </div>
              <p className="col-span-2 text-xs text-muted-foreground">
                Your login is used only for this session and is never stored.
              </p>
            </div>
          )}
          {(() => {
            const ready =
              authMode === "mine" ? !!myUsername.trim() : !!credentialId
            return (
              <div className="flex justify-end gap-2">
                {canAcceptHost && (
                  <Button
                    variant="outline"
                    onClick={() => void connect(true)}
                    disabled={!ready || connecting}
                  >
                    Accept new host & retry
                  </Button>
                )}
                <Button
                  onClick={() => void connect(false)}
                  disabled={!ready || connecting}
                >
                  {connecting ? "Connecting…" : "Connect"}
                </Button>
              </div>
            )
          })()}
        </div>
      </DialogContent>
    </Dialog>
  )
}
