import { useCallback, useEffect, useState } from "react"

import {
  LINK_PROBLEMS,
  answerHandOver,
  linkProblem,
  lookAtHandOver,
} from "@/lib/acknowledge"
import type {
  LinkHandOver,
  LinkHandOvers,
  LinkProblem,
} from "@/lib/acknowledge"
import { ApiError } from "@/lib/api"
import { useLinkToken } from "@/lib/link-token"
import { usePageTitle } from "@/lib/page-title"
import { AuthCard } from "@/components/auth-card"
import { Loading } from "@/components/loading"
import { useWhen } from "@/components/oncall/use-oncall"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

/** Where the mail about a hand-over lands (#245), without signing in. It only
 * shows the question: mail scanners open links too. A button answers. */
export function HandOverPage() {
  usePageTitle("On-call turn")
  const token = useLinkToken()
  return (
    <AuthCard subtitle="On call">
      {token === null ? (
        <Loading />
      ) : token ? (
        // Another link in the same tab starts over.
        <Requests key={token} token={token} />
      ) : (
        <p className="text-[13px]">Open the link in the mail again.</p>
      )}
    </AuthCard>
  )
}

function Requests({ token }: { token: string }) {
  const [answer, setAnswer] = useState<LinkHandOvers | null>(null)
  const [problem, setProblem] = useState<LinkProblem | null>(null)
  const [refused, setRefused] = useState("")
  const [busy, setBusy] = useState(false)

  const run = useCallback(async (ask: () => Promise<LinkHandOvers>) => {
    setBusy(true)
    setRefused("")
    try {
      setAnswer(await ask())
      setProblem(null)
    } catch (err) {
      const body = err instanceof ApiError ? err.body : null
      const why = (body as { detail?: unknown } | null)?.detail
      // Yes can be refused with a reason, and the question stays.
      if (err instanceof ApiError && err.status === 400 && why)
        setRefused([why].flat().join(" "))
      else setProblem(linkProblem(err))
    } finally {
      setBusy(false)
    }
  }, [])
  const look = useCallback(() => run(() => lookAtHandOver(token)), [run, token])
  useEffect(() => void look(), [look])

  if (problem === "ended")
    return <p className="text-[13px]">{LINK_PROBLEMS.ended}</p>
  if (!answer)
    return problem ? (
      <div className="grid gap-4">
        <p role="alert" className="text-[13px] text-destructive">
          {LINK_PROBLEMS[problem]}
        </p>
        <Button variant="outline" disabled={busy} onClick={() => void look()}>
          Try again
        </Button>
      </div>
    ) : (
      <Loading />
    )
  return (
    <div className="grid gap-4" aria-live="polite">
      <p className="text-[13px] font-medium">{answer.contact_name}</p>
      {answer.requests.map((r) => (
        <Request
          key={r.id}
          of={r}
          busy={busy}
          onAnswer={(accept) =>
            void run(() => answerHandOver(token, r.id, accept))
          }
        />
      ))}
      {(refused || problem) && (
        <p role="alert" className="text-[13px] text-destructive">
          {refused || (problem && LINK_PROBLEMS[problem])}
        </p>
      )}
    </div>
  )
}

function Request({
  of: r,
  busy,
  onAnswer,
}: {
  of: LinkHandOver
  busy: boolean
  onAnswer: (accept: boolean) => void
}) {
  const when = useWhen()
  return (
    <section className="grid gap-3 text-[13px]">
      <p>
        {r.asker_name} asks you to take a turn for{" "}
        <span className="font-medium">{r.team_name}</span>.
      </p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
        <dt className="text-muted-foreground">From</dt>
        <dd className="num">{when(r.start)}</dd>
        <dt className="text-muted-foreground">Until</dt>
        <dd className="num">{when(r.end)}</dd>
        {r.note && (
          <>
            <dt className="text-muted-foreground">Note</dt>
            <dd className="wrap-anywhere">{r.note}</dd>
          </>
        )}
      </dl>
      {r.state === "open" ? (
        <div className="grid grid-cols-2 gap-2">
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => onAnswer(false)}
          >
            No
          </Button>
          <Button disabled={busy} onClick={() => onAnswer(true)}>
            Yes
          </Button>
        </div>
      ) : r.state === "accepted" ? (
        <div className="flex items-center gap-2">
          <Badge variant="success">Accepted</Badge> The turn is yours.
        </div>
      ) : (
        <div className="flex items-center gap-2">
          <Badge variant="secondary">Declined</Badge> {r.asker_name} keeps the
          turn.
        </div>
      )}
    </section>
  )
}
