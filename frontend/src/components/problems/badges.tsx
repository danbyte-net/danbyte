import { Link } from "@tanstack/react-router"

import { STATUS, affectedText, kindOf } from "@/lib/problems"
import type {
  Affected,
  OpenProblems,
  ProblemKind,
  ProblemPerson,
  ProblemStatus,
} from "@/lib/problems"
import { OnCallPerson } from "@/components/oncall/person"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useMoment, useOpenProblem } from "./use-problems"

export function ProblemStatusBadge({ status }: { status: ProblemStatus }) {
  const s = STATUS[status]
  return <Badge variant={s.variant}>{s.label}</Badge>
}

/** The same for whoever reported it: nobody has it yet, so it was sent. */
export function MyStatusBadge({ status }: { status: ProblemStatus }) {
  return status === "new" ? (
    <Badge variant="secondary">Sent</Badge>
  ) : (
    <ProblemStatusBadge status={status} />
  )
}

/** How many are affected. Only Everybody stands out. */
export function AffectedCell({ affected }: { affected: Affected }) {
  return affected === "everybody" ? (
    <Badge variant="warning">Everybody</Badge>
  ) : (
    <span>{affectedText(affected)}</span>
  )
}

/** The object a problem is about, to its page. */
export function ProblemObjectLink({
  object,
}: {
  object: { object_type: ProblemKind; id: string | null; name: string }
}) {
  if (!object.id) return <span className="font-medium">{object.name}</span>
  return (
    <Link
      to={kindOf(object.object_type).to}
      params={{ id: object.id }}
      className="link font-medium"
    >
      {object.name}
    </Link>
  )
}

/** Whoever did something on a problem. An account without a contact, or a
 * link in a mail, has only a name. */
export function ProblemPersonName({ person }: { person: ProblemPerson }) {
  return <OnCallPerson contact={person} link={!!person.id} />
}

export function ProblemBadge() {
  return <Badge variant="warning">Problem reported</Badge>
}

/** Beside the name in a list, for an object with an open problem. */
export function ProblemMarker({ kind, id }: { kind: ProblemKind; id: string }) {
  const open = useOpenProblem(kind, id)
  return open ? <Marker open={open} /> : null
}

/** The state of the open problem, in a column of its own. */
export function ProblemStateCell({
  kind,
  id,
}: {
  kind: ProblemKind
  id: string
}) {
  const open = useOpenProblem(kind, id)
  if (!open) return <span className="text-muted-foreground">-</span>
  return open.state === "taken" ? (
    <ProblemStatusBadge status="taken" />
  ) : (
    <Badge variant="warning">Reported</Badge>
  )
}

function Marker({ open }: { open: OpenProblems["ids"][string] }) {
  const moment = useMoment()
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="inline-flex">
          <ProblemBadge />
        </span>
      </TooltipTrigger>
      <TooltipContent>
        Since {moment(open.since)}
        {open.state === "taken" && ", taken"}
      </TooltipContent>
    </Tooltip>
  )
}
