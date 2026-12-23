import type { HostKeyQuestion as Question } from "@/lib/logins"
import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/kv-card"

/** Before a password goes to a machine for the first time, or to one that
 * isn't the same any more: which machine it is, and whether that is right. */
export function HostKeyQuestion({
  question: q,
  machine,
  login,
  busy,
  onAgree,
  onBack,
}: {
  question: Question
  machine: string
  /** What the login is called: "AD admin". Empty for a typed one. */
  login: string
  busy: boolean
  onAgree: () => void
  onBack: () => void
}) {
  const moved = q.whole && q.changed === "address"
  const said = moved
    ? `The SSH host key of ${machine} was accepted for another address or port.`
    : q.whole
      ? `Nobody has accepted the SSH host key of ${machine} yet.`
      : q.changed === "key"
        ? `${machine} has another SSH host key than last time.`
        : q.changed === "address"
          ? `${machine} has another address than last time.`
          : login
            ? `First time ${login} goes to ${machine}.`
            : `First time you sign in to ${machine} with this key.`
  const known = moved
    ? "Accept it only when you know the machine moved here."
    : q.accepted
      ? "This key was accepted for the machine."
      : q.seen
        ? "Danbyte has seen this key here before, but nobody has accepted it."
        : "Compare its host key with the one the machine shows on its console."
  return (
    <div className="space-y-4">
      <div className="space-y-1 text-sm">
        <p className={q.changed === "key" ? "text-warning font-medium" : ""}>
          {said}
        </p>
        <p className="text-muted-foreground">{known}</p>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 rounded-md border border-border p-3 text-sm">
        <dt className="text-muted-foreground">Address</dt>
        <dd className="font-mono text-xs leading-5">{q.address}</dd>
        <dt className="whitespace-nowrap text-muted-foreground">Key type</dt>
        <dd className="font-mono text-xs leading-5">{q.key_type}</dd>
        <dt className="text-muted-foreground">Fingerprint</dt>
        <dd className="flex items-start gap-1 font-mono text-xs leading-5 break-all">
          {q.fingerprint}
          <CopyButton value={q.fingerprint} />
        </dd>
      </dl>
      {q.whole && (
        <p className="text-xs text-muted-foreground">
          Accepting counts for everybody and is recorded in the change log.
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={onBack} disabled={busy}>
          Back
        </Button>
        <Button onClick={onAgree} disabled={busy}>
          {busy
            ? "Connecting…"
            : q.whole
              ? "Accept and connect"
              : "Trust and connect"}
        </Button>
      </div>
    </div>
  )
}
