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
        {p.mine && !p.joined ? "You reported this" : "Reported"}{" "}
        <span className="num">{moment(p.since)}</span>.{" "}
        {p.state === "taken"
          ? `${p.team_name} is working on it.`
          : `Sent to ${p.team_name}.`}
        {p.joined && " You have it too."}
      </span>
      {p.public_message && (
        <span className="font-medium"> {p.public_message}</span>
      )}
      {p.waiting && (
        <span className="font-medium"> {p.team_name} has a question.</span>
      )}
      {p.can_open && !p.waiting ? (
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
              search={
                { tab: "mine", report: p.report_id ?? undefined } as never
              }
              className="link"
            >
              {p.waiting ? "Answer" : "My report"}
            </Link>
          </>
        )
      )}
    </span>
  )
}
