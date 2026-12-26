import { Link } from "@tanstack/react-router"

import { gapDraft, reachNow, reasonText, sortNow } from "@/lib/oncall"
import type {
  OnCallGap,
  OnCallNowTeam,
  OnCallTeamMini,
  ShiftDraft,
} from "@/lib/oncall"
import { useMe } from "@/lib/use-me"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { PhoneLink } from "@/components/cells/phone-link"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import { OnCallNowPerson, OnCallPerson } from "./person"
import { useWhen } from "./use-oncall"

/** A team's badge, to its page. */
export function TeamLink({ team }: { team: OnCallTeamMini }) {
  return (
    <Link to="/monitoring/on-call/$id" params={{ id: team.id }}>
      <ColorBadge name={team.name} color={team.color} />
    </Link>
  )
}

export function OnCallNowTable({ teams }: { teams: OnCallNowTeam[] }) {
  const when = useWhen()
  return (
    <Section title="On call now">
      <SimpleTable
        data={sortNow(teams)}
        getRowKey={(t) => t.id}
        columns={[
          {
            id: "team",
            header: "Team",
            cell: (t) => <TeamLink team={t} />,
          },
          {
            id: "person",
            header: "Person",
            flex: true,
            className: "min-w-64",
            cell: (t) => <OnCallNowPerson team={t} />,
          },
          ...(teams.some((t) => t.standby)
            ? [
                {
                  id: "standby",
                  header: "Standby",
                  cell: (t: OnCallNowTeam) =>
                    t.standby ? <OnCallPerson contact={t.standby} /> : dash,
                },
              ]
            : []),
          {
            id: "phone",
            header: "Phone",
            cell: (t) => {
              const phone = reachNow(t)?.phone
              return phone ? <PhoneLink phone={phone} /> : dash
            },
          },
          {
            id: "email",
            header: "Email",
            cell: (t) => {
              const email = reachNow(t)?.email
              return email ? (
                <a href={`mailto:${email}`} className="link font-mono">
                  {email}
                </a>
              ) : (
                dash
              )
            },
          },
          {
            id: "until",
            header: "Until",
            className: "num",
            cell: (t) => (t.end ? when(t.end) : dash),
          },
          {
            id: "next",
            header: "Next",
            cell: (t) =>
              t.next?.contact ? (
                <>
                  <OnCallPerson contact={t.next.contact} />
                  {/* Only when it isn't the handover beside it. */}
                  {t.next.start !== t.end && (
                    <span className="num text-muted-foreground">
                      {" "}
                      {when(t.next.start)}
                    </span>
                  )}
                </>
              ) : (
                dash
              ),
          },
        ]}
      />
    </Section>
  )
}

/** The gaps of the next 30 days, each with the button that fills it. */
export function GapList({
  gaps,
  onFill,
}: {
  gaps: OnCallGap[]
  onFill: (draft: ShiftDraft) => void
}) {
  const when = useWhen()
  const { canDo } = useMe()
  if (gaps.length === 0) return null
  return (
    <Section title="Nobody on call, next 30 days" count={gaps.length}>
      <SimpleTable
        data={gaps}
        getRowKey={(g) => `${g.team.id}|${g.start}`}
        columns={[
          {
            id: "team",
            header: "Team",
            cell: (g) => <TeamLink team={g.team} />,
          },
          {
            id: "from",
            header: "From",
            className: "num",
            cell: (g) => when(g.start),
          },
          {
            id: "to",
            header: "To",
            className: "num",
            cell: (g) => when(g.end),
          },
          {
            id: "reason",
            header: "Reason",
            flex: true,
            className: "min-w-48",
            cell: (g) =>
              g.contact
                ? `${g.contact.name}: ${reasonText(g.reason).toLowerCase()}`
                : reasonText(g.reason),
          },
          {
            id: "fallback",
            header: "Fallback",
            cell: (g) => <OnCallPerson contact={g.fallback} />,
          },
          {
            id: "actions",
            header: "",
            align: "right",
            cell: (g) =>
              canDo("oncallteam", "change") && (
                <Button
                  size="xs"
                  variant="outline"
                  writes="POST /api/oncall/shifts/"
                  onClick={() => onFill(gapDraft(g, Date.now()))}
                >
                  Fill
                </Button>
              ),
          },
        ]}
      />
    </Section>
  )
}
