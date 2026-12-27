import type { HostKeyQuestion as Question } from "@/lib/logins"
import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/kv-card"

/** Before a password goes to a machine for the first time, or to one that
 * isn't the same any more: which machine it is, and whether that is right. */
export function HostKeyQuestion({
  question: q,
  machine,
  login,
  chosen = false,
  busy,
  onAgree,
  onBack,
}: {
  question: Question
  machine: string
  /** What the login is called: "AD admin". Empty for a typed one. */
  login: string
  /** The person chose this address instead of the usual one. */
  chosen?: boolean
  busy: boolean
  onAgree: () => void
  onBack: () => void
}) {
  const moved = q.whole && q.changed === "address"
  // Another address of the host, by choice: nothing has changed, but it is
  // either the same key as elsewhere or another host.
  const other = chosen && q.changed !== ""
  const said =
    other && q.changed === "key"
      ? `${machine} has a different SSH host key at this address.`
      : other && !q.whole
        ? `${login || "This login"} was never used at this address of ${machine}.`
        : moved
          ? `The SSH host key of ${machine} was accepted for another address or port.`
          : q.whole
            ? `The SSH host key of ${machine} is not accepted yet.`
            : q.changed === "key"
              ? `${machine} has a different SSH host key than last time.`
              : q.changed === "address"
                ? `${machine} has a different address than last time.`
                : login
                  ? `${login} was never used on ${machine} before.`
                  : `You never signed in to ${machine} with this key before.`
  const known =
    other && q.changed === "key"
      ? "Another host may answer there. Compare the host key with the one on the console of the host."
      : other
        ? "It shows the same key as at another address of this host."
        : moved
          ? "Accept it only if you know why it changed."
          : q.accepted
            ? "This key is accepted for this host."
            : q.seen
              ? "Danbyte saw this key here before, but nobody accepted it."
              : "Compare the host key with the one on the console of the host."
  return (
    <div className="space-y-4">
      <div className="space-y-1 text-sm">
        <p
          className={
            q.changed === "key"
              ? "font-medium text-amber-600 dark:text-amber-400"
              : ""
          }
        >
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
          You accept the key for all users. This is saved in the change log.
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={onBack} disabled={busy}>
          Back
        </Button>
        <Button onClick={onAgree} disabled={busy}>
          {busy ? "Connecting…" : "Accept and connect"}
        </Button>
      </div>
    </div>
  )
}
