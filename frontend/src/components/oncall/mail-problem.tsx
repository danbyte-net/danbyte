import { Link } from "@tanstack/react-router"
import { AlertTriangle } from "lucide-react"

import type { OnCallMailProblem } from "@/lib/oncall"
import { toSetting } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"
import { useOnCallNow } from "./use-oncall"

/** Teams a line names; the rest are counted. */
const NAMED = 5

/** Above the on-call page, or the page of one `team`, when alerts don't reach
 * people: why, and the way to the place that fixes it for who may open it. */
export function MailProblem({ team }: { team?: string }) {
  const { data } = useOnCallNow()
  const problems = (data?.mail_problems ?? []).filter(
    (p) => !team || !p.teams.length || p.teams.some((t) => t.id === team)
  )
  if (!problems.length) return null
  return (
    <div className="grid gap-2">
      {problems.map((p) => (
        // The amber of a list that is cut off (list-page-shell.tsx).
        <p
          key={p.code}
          role="status"
          className="flex items-center gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-700 dark:text-amber-400"
        >
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span>
            <Line problem={p} own={!!team} />
          </span>
        </p>
      ))}
    </div>
  )
}

function Line({
  problem: p,
  own,
}: {
  problem: OnCallMailProblem
  own: boolean
}) {
  const { canDo, canManage, canManageDeployment } = useMe()
  const link = "underline underline-offset-2"
  const server = canManage && (
    <Link {...toSetting("email.server")} className={link}>
      Mail server
    </Link>
  )
  switch (p.code) {
    case "no_server":
      return <>No alert mails: there is no mail server. {server}</>
    case "server_failing":
      return <>No alert mails: the mail server doesn't answer. {server}</>
    case "no_channel":
      return (
        <>
          No alerts for {own ? "this team" : <Teams teams={p.teams} />}: not on
          a channel.{" "}
          {canDo("notificationchannel", "view") && (
            <Link
              to="/alerts"
              search={{ tab: "channels" } as never}
              className={link}
            >
              Channels
            </Link>
          )}
        </>
      )
    case "no_fallback":
      return (
        <>
          The fallback of {own ? "this team" : <Teams teams={p.teams} />} can't
          be reached.
        </>
      )
    case "no_address":
      return (
        <>
          Mails have no Acknowledge button: the address of Danbyte is not set.{" "}
          {canManageDeployment && (
            <Link {...toSetting("network.address")} className={link}>
              Address of Danbyte
            </Link>
          )}
        </>
      )
  }
}

function Teams({ teams }: Pick<OnCallMailProblem, "teams">) {
  const more = teams.length - NAMED
  return (
    <>
      {teams.slice(0, NAMED).map((t, i) => (
        <span key={t.id}>
          {i > 0 && ", "}
          <Link
            to="/on-call/$id"
            params={{ id: t.id }}
            className="underline underline-offset-2"
          >
            {t.name}
          </Link>
        </span>
      ))}
      {more > 0 && ` and ${more} more`}
    </>
  )
}
