import { Link } from "@tanstack/react-router"

import { kindOf } from "@/lib/problems"
import type { KnownProblem } from "@/lib/problems"
import { useMoment } from "./use-problems"

/** "Reported 09:12. Servers is working on it. Mail is back at 11:00." */
export function ProblemLine({ problem: p }: { problem: KnownProblem }) {
  const moment = useMoment()
  return (
    <span className="wrap-anywhere">
      {p.via && (
        <>
          <Link
            to={kindOf(p.via.object_type).to}
            params={{ id: p.via.id }}
            className="link font-mono"
          >
            {p.via.name}
          </Link>
          {": "}
        </>
      )}
      <span className="text-muted-foreground">
        {p.mine ? "You reported this" : "Reported"}{" "}
        <span className="num">{moment(p.since)}</span>.{" "}
        {p.state === "taken"
          ? `${p.team_name} is working on it.`
          : `Sent to ${p.team_name}.`}
        {p.joined && !p.mine && " You have it too."}
      </span>
      {p.public_message && (
        <span className="font-medium"> {p.public_message}</span>
      )}
      {p.can_open ? (
        <>
          {" "}
          <Link
            to="/monitoring/problems/$id"
            params={{ id: p.id }}
            className="link num"
          >
            {p.number}
          </Link>
        </>
      ) : (
        (p.mine || p.joined) && (
          <>
            {" "}
            <Link
              to="/monitoring/problems"
              search={{ tab: "mine" } as never}
              className="link"
            >
              My reports
            </Link>
          </>
        )
      )}
    </span>
  )
}
