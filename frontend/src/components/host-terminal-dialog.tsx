import { useCallback, useEffect, useRef, useState } from "react"
import type { ReactNode } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { TerminalSquare, TriangleAlert } from "lucide-react"

import type { ProofReason } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import type { ConnectHost } from "@/lib/connect-host"
import { addressLabel, useConnectAddress } from "@/lib/host-addresses"
import { pickHere, refreshLogins, useLoginChoices, whose } from "@/lib/logins"
import type { HostKeyQuestion as Question } from "@/lib/logins"
import { ProofCancelled, askForProof } from "@/lib/prove"
import { TerminalClient } from "@/lib/terminal-client"
import { useMe } from "@/lib/use-me"
import { Loading } from "@/components/loading"
import { HostKeyQuestion } from "@/components/logins/host-key-question"
import { MyLoginDialog } from "@/components/logins/my-login-dialog"
import { SecretField } from "@/components/logins/secret-field"
import { QueryError } from "@/components/query-error"
import {
  FormCheckbox,
  FormCombobox,
  FormRow,
  FormSelect,
  FormText,
} from "@/components/forms"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

type Phase = "picking" | "connecting" | "question" | "error"

const TYPED = "typed"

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
  tab: "certificates"
  onNavigate: () => void
  children: ReactNode
}) {
  if (host.kind === "device") {
    return (
      <Link
        to="/devices/$id"
        params={{ id: host.id }}
        search={{ tab: tab }}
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
      search={{ tab: tab }}
      className="link font-medium"
      onClick={onNavigate}
    >
      {children}
    </Link>
  )
}

/**
 * Opens a browser terminal: which login, and whether the machine is the right
 * one. The secret of a kept login never reaches the browser - its id is sent and
 * the server reads it, once the machine has shown a host key it trusts. Once
 * connected the terminal is no longer this dialog's:
 * components/terminal-dock.tsx shows it, over any page.
 */
export function HostTerminalDialog({
  host,
  open,
  onOpenChange,
  as,
}: {
  host: ConnectHost
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Connect with this login right away. */
  as?: string
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <TerminalSquare className="h-4 w-4" /> Terminal - {host.name}
          </DialogTitle>
        </DialogHeader>
        {/* Mounted per opening, so nothing typed outlives the dialog. */}
        <TerminalOpener
          host={host}
          as={as}
          onClose={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  )
}

function TerminalOpener({
  host,
  as,
  onClose,
}: {
  host: ConnectHost
  as?: string
  onClose: () => void
}) {
  const { me } = useMe()
  const choices = useLoginChoices(host, true)
  const at = useConnectAddress(host, true)
  const { asked } = at
  // Where the machine that showed its key was called: a yes is for there.
  const [questionAt, setQuestionAt] = useState("")
  const [picked, setPicked] = useState<string | null>(as ?? null)
  const [username, setUsername] = useState(me.username ?? "")
  const [password, setPassword] = useState("")
  const [phase, setPhase] = useState<Phase>(as ? "connecting" : "picking")
  const [message, setMessage] = useState("")
  const [code, setCode] = useState<string | null>(null)
  const [question, setQuestion] = useState<Question | null>(null)
  const [adding, setAdding] = useState(false)
  // The login to offer first here from now on, once it got in.
  const [keep, setKeep] = useState("")
  const qc = useQueryClient()

  const logins = choices.data?.logins ?? []
  const choice = picked ?? choices.data?.best ?? ""
  const current = choice || (choices.data && !logins.length ? TYPED : "")
  const login = logins.find((l) => l.choice === current)

  // The one being opened, until it is there. Closing the dialog stops it.
  const opening = useRef<TerminalClient | null>(null)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      opening.current?.dispose()
      opening.current = null
    }
  }, [])

  const connect = useCallback(
    async (
      who: string,
      accept: string,
      address: string,
      proved = false
    ): Promise<void> => {
      setPhase("connecting")
      const client = new TerminalClient()
      opening.current?.dispose()
      opening.current = client
      const got = await client.start(
        host,
        {
          query: { login: who, ...(address ? { address } : {}) },
          ...(who === TYPED
            ? { typed: { username: username.trim(), password } }
            : {}),
        },
        accept,
        me.id ?? 0
      )
      if (opening.current !== client) return
      opening.current = null
      if (got.ok) {
        if (keep === who)
          pickHere(qc, host, who.slice("personal:".length)).catch(apiErrorToast)
        else refreshLogins(qc)
        onClose()
        return
      }
      if (got.code === "proof_required" && !proved) {
        // Once, and then on with what was asked for.
        try {
          await askForProof({
            ...(got.frame as ProofReason | undefined),
            hint: "You can type a login instead.",
          })
        } catch (err) {
          if (!alive.current) return
          setMessage(err instanceof ProofCancelled ? "" : got.message)
          setPhase(err instanceof ProofCancelled ? "picking" : "error")
          return
        }
        if (alive.current) await connect(who, accept, address, true)
        return
      }
      // No longer an address of this host: ask which ones there are now.
      if (got.code === "address")
        void qc.invalidateQueries({
          queryKey: ["host-addresses", host.kind, host.id],
        })
      setCode(got.code)
      setMessage(got.message)
      const asks = got.code === "hostkey_confirm"
      setQuestionAt(address)
      setQuestion(asks ? (got.frame as unknown as Question) : null)
      setPhase(asks ? "question" : "error")
    },
    [host, keep, me.id, onClose, password, qc, username]
  )

  // One press in the menu: straight to the machine.
  const started = useRef(false)
  useEffect(() => {
    if (!as || !at.ready || started.current) return
    started.current = true
    void connect(as, "", asked)
  }, [as, asked, at.ready, connect])

  if (phase === "question" && question)
    return (
      <HostKeyQuestion
        question={question}
        machine={host.name}
        chosen={!!questionAt}
        login={login?.name ?? ""}
        busy={false}
        onAgree={() => void connect(current, question.fingerprint, questionAt)}
        onBack={() => setPhase("picking")}
      />
    )
  if (phase === "connecting" && (as || question))
    return (
      <div className="grid justify-items-center gap-2 py-6">
        <Loading label={false} />
        <p className="text-sm text-muted-foreground">
          {login ? `Connecting as ${login.name}…` : "Connecting…"}
        </p>
      </div>
    )
  if (choices.isLoading || !at.ready) return <Loading />
  if (choices.isError) return <QueryError error={choices.error} />

  const connecting = phase === "connecting"
  const ready =
    current === TYPED ? !!username.trim() : !!login && !login.problem
  return (
    <form
      className="grid gap-4"
      autoComplete="off"
      onSubmit={(e) => {
        e.preventDefault()
        e.stopPropagation()
        if (ready && !connecting) void connect(current, "", asked)
      }}
    >
      {phase === "error" && (
        <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm">
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
          <span>
            {message}{" "}
            {code?.startsWith("hostkey") && (
              <HostTabLink host={host} tab="certificates" onNavigate={onClose}>
                SSH host keys
              </HostTabLink>
            )}
          </span>
        </div>
      )}
      {at.offered.length > 0 && (
        <FormSelect
          label="Address"
          value={at.current?.id ?? null}
          onChange={(id) => id && at.choose(id)}
          options={at.offered.map((a) => ({
            value: a.id,
            label: (
              <span className="flex items-center gap-2">
                <span className="font-mono text-xs">{a.address}</span>
                <span className="text-xs text-muted-foreground">
                  {addressLabel(a)}
                </span>
              </span>
            ),
          }))}
        />
      )}
      <FormCombobox
        label="Connect as"
        value={current || null}
        onChange={(v) => setPicked(v ?? "")}
        options={[
          ...logins.map((l) => ({
            value: l.choice,
            label:
              !l.username || l.name === l.username
                ? l.name
                : `${l.name} (${l.username})`,
            group: whose(l, host),
          })),
          { value: TYPED, label: "Type a login", group: "Not saved" },
        ]}
        placeholder="Pick a login"
      />
      {login?.problem && (
        <p className="text-sm text-muted-foreground">{login.problem}</p>
      )}
      {login?.source === "personal" &&
        login.rule !== "picked" &&
        !login.problem && (
          <FormCheckbox
            label="Use this login here from now on"
            checked={keep === current}
            onChange={(on) => setKeep(on ? current : "")}
          />
        )}
      {current === TYPED && (
        <>
          <FormRow>
            <FormText
              label="Username"
              mono
              value={username}
              onChange={setUsername}
              autoComplete="off"
            />
            <SecretField
              label="Password"
              value={password}
              onChange={setPassword}
            />
          </FormRow>
          <p className="text-xs text-muted-foreground">
            Used for this session only.
          </p>
        </>
      )}
      <div className="flex items-center gap-2">
        {choices.data?.may_save && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="mr-auto"
            onClick={() => setAdding(true)}
          >
            Save as a personal login
          </Button>
        )}
        <Button
          type="submit"
          className="ml-auto"
          disabled={!ready || connecting}
        >
          {connecting ? "Connecting…" : "Connect"}
        </Button>
      </div>
      {adding && (
        <MyLoginDialog
          login={null}
          keysOnly={choices.data?.keys_only}
          onClose={() => setAdding(false)}
          onDone={(l) => setPicked(`personal:${l.id}`)}
        />
      )}
    </form>
  )
}
