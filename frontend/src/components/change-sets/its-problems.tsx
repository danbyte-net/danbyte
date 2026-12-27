import { Fragment } from "react"
import { Link } from "@tanstack/react-router"

import type { ChangeSetChanges } from "@/lib/api"

/** The reported problems a set is linked to, in the line under its name. */
export function ItsProblems({
  problems,
}: {
  problems: ChangeSetChanges["problems"]
}) {
  if (!problems) return null
  const { seen, hidden } = problems
  if (!seen.length && !hidden) return null
  return (
    <>
      {seen.length ? " · For problem " : " · For "}
      {seen.map((p, i) => (
        <Fragment key={p.id}>
          {i > 0 && ", "}
          <Link
            to="/monitoring/problems/$id"
            params={{ id: p.id }}
            className="link"
          >
            {p.number} {p.name}
          </Link>
        </Fragment>
      ))}
      {hidden > 0 &&
        (seen.length
          ? ` and ${hidden} more that you can't open`
          : `${hidden} ${hidden === 1 ? "problem" : "problems"} that you can't open`)}
    </>
  )
}
