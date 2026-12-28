import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import { dayIn } from "@/lib/datetime"
import { rotationLines, turnText } from "@/lib/oncall"
import type { OnCallMember, OnCallTeam } from "@/lib/oncall"
import { SortHeader } from "@/components/data-table"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { numidColumn } from "@/components/cells/numid"
import { tagsColumn } from "@/components/cells/tag-list"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"
import { OnCallNowPerson, OnCallPerson } from "@/components/oncall/person"
import { useWhen } from "@/components/oncall/use-oncall"

/** "Anna (standby Carla), Bo". */
export function membersText(members: readonly OnCallMember[]): string {
  return members
    .map((m) => (m.standby ? `${m.name} (standby ${m.standby.name})` : m.name))
    .join(", ")
}

const today = () => dayIn(Date.now(), "UTC")

/** The people of the rotations that count today, in their order. */
export function rotationText(t: OnCallTeam): string {
  return rotationLines(t.rotations, today())
    .map(
      (r) =>
        `${r.name ? `${r.name}: ` : ""}${membersText(r.members)} · ${turnText(r.turn_days).toLowerCase()}`
    )
    .join("; ")
}

function steps(t: OnCallTeam, next: string): string {
  const who = [
    rotationLines(t.rotations, today()).some((r) =>
      r.members.some((m) => m.standby)
    ) && "standby",
    !t.skip_second && (t.second?.name ?? next),
    "fallback",
  ].filter((v): v is string => !!v)
  who[0] = who[0][0].toUpperCase() + who[0].slice(1)
  return who.join(", ")
}

/** Who is asked in turn: "Standby, next in the rotation, fallback". */
export function secondText(t: OnCallTeam): string {
  return `${steps(t, "next in the rotation")}. ${t.step_minutes} min each`
}

/** The same for a table: "Standby, next, fallback · 15 min". */
export function stepsText(t: OnCallTeam): string {
  return `${steps(t, "next")} · ${t.step_minutes} min`
}

function When({ iso }: { iso: string }) {
  return <span className="num whitespace-nowrap">{useWhen()(iso)}</span>
}

/** On-call teams: the one definition of their columns. */
export function buildOnCallTeamColumns(opts: {
  humanIds?: boolean
  actions?: ActionsColumnOpts<OnCallTeam>
}): ColumnDef<OnCallTeam, unknown>[] {
  return [
    ...(opts.humanIds
      ? [numidColumn<OnCallTeam>({ get: (t) => t.numid ?? null })]
      : []),
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Team" />,
      cell: ({ row: { original: t } }) => (
        <Link to="/on-call/$id" params={{ id: t.id }}>
          <ColorBadge name={t.name} color={t.color} />
        </Link>
      ),
    },
    {
      id: "now",
      accessorFn: (t) => t.now?.contact?.name ?? "",
      header: ({ column }) => (
        <SortHeader column={column} label="On call now" />
      ),
      cell: ({ row: { original: t } }) =>
        t.now ? <OnCallNowPerson team={t.now} /> : dash,
    },
    {
      id: "handover",
      accessorFn: (t) => t.now?.next?.start ?? "",
      header: ({ column }) => (
        <SortHeader column={column} label="Next handover" />
      ),
      cell: ({ row: { original: t } }) =>
        t.now?.next ? <When iso={t.now.next.start} /> : dash,
    },
    {
      id: "rotation",
      accessorFn: rotationText,
      header: "Rotation",
      cell: ({ row: { original: t } }) => rotationText(t) || dash,
    },
    {
      id: "second",
      accessorFn: (t) => t.step_minutes,
      header: "If nobody acknowledges",
      cell: ({ row: { original: t } }) => stepsText(t),
    },
    {
      id: "fallback",
      accessorFn: (t) => t.fallback.name,
      header: ({ column }) => (
        <SortHeader column={column} label="If nobody is on call" />
      ),
      cell: ({ row: { original: t } }) => <OnCallPerson contact={t.fallback} />,
    },
    tagsColumn<OnCallTeam>({ getTags: (t) => t.tags ?? [] }),
    ...(opts.actions ? [actionsColumn<OnCallTeam>(opts.actions)] : []),
  ]
}
