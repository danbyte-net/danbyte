import { useCallback, useEffect, useState } from "react"

import { acknowledgeLink, linkProblem, lookAtLink } from "@/lib/acknowledge"
import type {
  LinkAlert,
  LinkAnswer,
  LinkProblem,
  LinkReport,
} from "@/lib/acknowledge"
import { useLinkToken } from "@/lib/link-token"
import { usePageTitle } from "@/lib/page-title"
import { AuthCard } from "@/components/auth-card"
import { Loading } from "@/components/loading"
import { SeverityBadge } from "@/components/monitoring/severity-badge"
import { useWhen } from "@/components/oncall/use-oncall"
import { AffectedCell } from "@/components/problems/badges"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

const PROBLEMS: Record<LinkProblem, string> = {
  ended: "This link has ended.",
  busy: "Too many tries. Wait a minute.",
  failed: "Danbyte doesn't answer.",
}

/** Where the link in an on-call mail lands (#245), without signing in. It only
 * shows the alerts: mail scanners open links too. The button acknowledges. */
export function AcknowledgePage() {
  usePageTitle("Acknowledge")
  const token = useLinkToken()
  return (
    <AuthCard subtitle="On call">
      {token === null ? (
        <Loading />
      ) : token ? (
        // Another link in the same tab starts over.
        <LinkAlerts key={token} token={token} />
      ) : (
        <p className="text-[13px]">Open the link in the mail again.</p>
      )}
    </AuthCard>
  )
}

function LinkAlerts({ token }: { token: string }) {
  const [answer, setAnswer] = useState<LinkAnswer | null>(null)
  const [problem, setProblem] = useState<LinkProblem | null>(null)
  const [busy, setBusy] = useState(false)

  const run = useCallback(
    async (ask: (token: string) => Promise<LinkAnswer>) => {
      setBusy(true)
      try {
        setAnswer(await ask(token))
        setProblem(null)
      } catch (err) {
        setProblem(linkProblem(err))
      } finally {
        setBusy(false)
      }
    },
    [token]
  )
  useEffect(() => void run(lookAtLink), [run])

  if (problem === "ended")
    return <p className="text-[13px]">{PROBLEMS.ended}</p>
  if (!answer)
    return problem ? (
      <div className="grid gap-4">
        <p role="alert" className="text-[13px] text-destructive">
          {PROBLEMS[problem]}
        </p>
        <Button
          variant="outline"
          disabled={busy}
          onClick={() => void run(lookAtLink)}
        >
          Try again
        </Button>
      </div>
    ) : (
      <Loading />
    )

  const problems = answer.problems ?? []
  const open = [...answer.alerts, ...problems].some((a) => a.state === "open")
  return (
    <div className="grid gap-4">
      <p className="text-[13px]">
        <span className="font-medium">{answer.contact_name}</span>
        {answer.team_names.length > 0 && (
          <span className="text-muted-foreground">
            {" · "}
            {answer.team_names.join(", ")}
          </span>
        )}
      </p>
      <ul aria-live="polite" className="divide-y divide-border">
        {answer.alerts.map((a, i) => (
          <AlertRow key={i} alert={a} />
        ))}
        {problems.map((p) => (
          <ProblemRow key={p.number} problem={p} />
        ))}
      </ul>
      {problem && (
        <p role="alert" className="text-[13px] text-destructive">
          {PROBLEMS[problem]}
        </p>
      )}
      {open && (
        // Stays in reach under a long list.
        <div className="sticky bottom-0 -mx-6 -mb-6 rounded-b-lg bg-white px-6 pt-2 pb-6 dark:bg-zinc-950">
          <Button
            className="w-full"
            disabled={busy}
            onClick={() => void run(acknowledgeLink)}
          >
            {/* The word of the problem's page, when it is only that. */}
            {answer.alerts.length === 0
              ? busy
                ? "Taking…"
                : problems.length > 1
                  ? `Take all ${problems.length} problems`
                  : "Take"
              : busy
                ? "Acknowledging…"
                : "Acknowledge"}
          </Button>
        </div>
      )}
    </div>
  )
}

function AlertRow({ alert: a }: { alert: LinkAlert }) {
  const when = useWhen()
  return (
    <li className="grid gap-1 py-3 text-[13px] first:pt-0 last:pb-0">
      <div className="flex items-start justify-between gap-2">
        <span className="min-w-0 font-medium wrap-anywhere">{a.title}</span>
        <SeverityBadge severity={a.severity} />
      </div>
      <span className="font-mono wrap-anywhere">{a.target}</span>
      <span className="num text-muted-foreground">{when(a.opened_at)}</span>
      <State of={a} acknowledged="Acknowledged" resolved="Resolved" />
    </li>
  )
}

function ProblemRow({ problem: p }: { problem: LinkReport }) {
  const when = useWhen()
  return (
    <li className="grid gap-1 py-3 text-[13px] first:pt-0 last:pb-0">
      <div className="flex items-start justify-between gap-2">
        <span className="min-w-0 font-medium wrap-anywhere">{p.object}</span>
        <AffectedCell affected={p.affected} />
      </div>
      <span className="wrap-anywhere whitespace-pre-line">{p.text}</span>
      <span className="num text-muted-foreground">
        {p.number}, {when(p.reported_at)}
      </span>
      <State of={p} acknowledged="Taken" resolved="Solved" />
      {p.id && p.state !== "open" && (
        // A new page load: this one runs without a sign-in.
        <a href={`/monitoring/problems/${p.id}`} className="link w-fit">
          Open the problem
        </a>
      )}
    </li>
  )
}

/** Who took it already, or that it is over. */
function State({
  of: a,
  acknowledged,
  resolved,
}: {
  of: Pick<LinkAlert, "state" | "acknowledged_by" | "acknowledged_at">
  acknowledged: string
  resolved: string
}) {
  const when = useWhen()
  if (a.state === "resolved")
    return <Badge variant="secondary">{resolved}</Badge>
  if (a.state !== "acknowledged") return null
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <Badge variant="success">{acknowledged}</Badge>
      <span className="num">
        {[a.acknowledged_by, a.acknowledged_at && when(a.acknowledged_at)]
          .filter(Boolean)
          .join(", ")}
      </span>
    </div>
  )
}
