import { Link } from "@tanstack/react-router"
import { AlertTriangle } from "lucide-react"

import { toSetting } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"
import { useOnCallNow } from "./use-oncall"

/** Above the on-call page when no alert reaches anybody by mail: why, and the
 * way to the place that fixes it for who may open it. */
export function MailProblem() {
  const { data } = useOnCallNow()
  const { canDo, canManage } = useMe()
  const problem = data?.mail_problem
  if (!problem) return null
  return (
    // The amber of a list that is cut off (list-page-shell.tsx).
    <p
      role="status"
      className="flex items-center gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-800 dark:text-amber-300"
    >
      <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
      <span>
        {problem === "no_server" ? (
          <>
            No alert mails: there is no mail server.{" "}
            {canManage && (
              <Link
                {...toSetting("email.server")}
                className="underline underline-offset-2"
              >
                Mail server
              </Link>
            )}
          </>
        ) : (
          <>
            No alert mails: no email channel has an on-call team.{" "}
            {canDo("notificationchannel", "view") && (
              <Link
                to="/alerts"
                search={{ tab: "channels" } as never}
                className="underline underline-offset-2"
              >
                Channels
              </Link>
            )}
          </>
        )}
      </span>
    </p>
  )
}
