import { useState } from "react"
import { Link } from "@tanstack/react-router"

import { gapDraft, reachNow, reasonText, sortNow } from "@/lib/oncall"
import type {
  OnCallGap,
  OnCallNowTeam,
  OnCallTeamMini,
  ShiftDraft,
} from "@/lib/oncall"
import { useMe } from "@/lib/use-me"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { PhoneLink } from "@/components/cells/phone-link"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import {
  AwayBadge,
  InsteadOf,
  OnCallAvatar,
  OnCallNowPerson,
  OnCallPerson,
} from "./person"
import { TakeOverButtons } from "./take-over"
import { useWhen } from "./use-oncall"

/** A team's badge, to its page. */
export function TeamLink({ team }: { team: OnCallTeamMini }) {
  return (
    <Link to="/on-call/$id" params={{ id: team.id }}>
      <ColorBadge name={team.name} color={team.color} />
    </Link>
  )
}

type View = "grid" | "list"

/** Up to this many teams are cards, until somebody chooses. */
const GRID_UP_TO = 5

/** Who is on call, as cards or as rows. The choice is kept with the person. */
export function OnCallNowSection({ teams }: { teams: OnCallNowTeam[] }) {
  const { values, setPref } = useUserPrefs()
  // Drawn at once, saved behind it.
  const [picked, setPicked] = useState<View | null>(null)
  const saved = values.on_call_view
  const view =
    picked ??
    (saved === "grid" || saved === "list"
      ? saved
      : teams.length <= GRID_UP_TO
        ? "grid"
        : "list")
  return (
    <Section
      title="On call now"
      actions={
        teams.length > 0 && (
          <SegmentedTabs<View>
            label="View"
            value={view}
            onValueChange={(v) => {
              setPicked(v)
              setPref("on_call_view", v)
            }}
            items={[
              { value: "grid", label: "Grid" },
              { value: "list", label: "List" },
            ]}
          />
        )
      }
    >
      {view === "grid" && teams.length > 0 ? (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(18rem,1fr))] gap-3">
          {sortNow(teams).map((t) => (
            <TeamCard key={t.id} team={t} />
          ))}
        </div>
      ) : (
        <NowTable teams={teams} />
      )}
    </Section>
  )
}

function TeamCard({ team: t }: { team: OnCallNowTeam }) {
  const when = useWhen()
  const reach = reachNow(t)
  const next = t.next?.contact
  return (
    <div
      data-team={t.name}
      className="flex min-w-0 flex-col gap-3 rounded-lg border border-border bg-card p-4 text-[13px]"
    >
      {/* The buttons stand here, so the name has the width of the card. The
          height is that of a button, also without one. */}
      <div className="flex min-h-6 min-w-0 items-center gap-2">
        <TeamLink team={t} />
        {t.rotation && (
          <span className="truncate text-muted-foreground">{t.rotation}</span>
        )}
        <span className="ml-auto shrink-0">
          <TakeOverButtons team={t} />
        </span>
      </div>
      <div className="flex min-w-0 items-center gap-3">
        {t.state === "on" && t.contact && (
          <OnCallAvatar
            contact={t.contact}
            size="lg"
            className="size-11 text-sm"
          />
        )}
        <div className="min-w-0 space-y-0.5">
          <div className="font-medium">
            {t.state === "on" && t.contact ? (
              <OnCallPerson contact={t.contact} avatar={false} />
            ) : (
              <OnCallNowPerson team={t} />
            )}
          </div>
          {t.cover?.instead_of && t.state === "on" && (
            <p className="truncate">
              <InsteadOf cover={t.cover} />
            </p>
          )}
          {t.away && t.state === "on" && <AwayBadge contact={t.away} />}
          {t.end && (
            <p className="num truncate text-muted-foreground">
              Until {when(t.end)}
            </p>
          )}
        </div>
      </div>
      {(reach?.phone || reach?.email) && (
        <div className="grid min-w-0 gap-1">
          {reach.phone && (
            <span>
              <PhoneLink phone={reach.phone} />
            </span>
          )}
          {reach.email && (
            <a
              href={`mailto:${reach.email}`}
              className="link truncate font-mono"
            >
              {reach.email}
            </a>
          )}
        </div>
      )}
      {(t.standby || next) && (
        <dl className="mt-auto grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 border-t border-border pt-3">
          {t.standby && (
            <>
              <dt className="text-muted-foreground">Standby</dt>
              <dd className="min-w-0">
                <OnCallPerson contact={t.standby} />
              </dd>
            </>
          )}
          {next && t.next && (
            <>
              <dt className="text-muted-foreground">Next</dt>
              <dd className="min-w-0">
                <OnCallPerson contact={next} />
                {t.next.start !== t.end && (
                  <span className="num text-muted-foreground">
                    {" "}
                    {when(t.next.start)}
                  </span>
                )}
              </dd>
            </>
          )}
        </dl>
      )}
    </div>
  )
}

function NowTable({ teams }: { teams: OnCallNowTeam[] }) {
  const when = useWhen()
  return (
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
          className: "min-w-52",
          cell: (t) => <OnCallNowPerson team={t} />,
        },
        ...(teams.some((t) => t.rotation)
          ? [
              {
                id: "rotation",
                header: "Rotation",
                cell: (t: OnCallNowTeam) => t.rotation || dash,
              },
            ]
          : []),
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
        ...(teams.some(
          (t) =>
            t.can_take_over ||
            t.can_give_back ||
            t.can_hand_over ||
            t.can_step_away
        )
          ? [
              {
                id: "actions",
                header: "",
                align: "right" as const,
                stuck: true,
                cell: (t: OnCallNowTeam) => <TakeOverButtons team={t} />,
              },
            ]
          : []),
      ]}
    />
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
            id: "alerts",
            header: "Alerts go to",
            cell: (g) => (
              <div className="grid gap-1">
                {(g.alerts_to ?? []).map((r, i) => (
                  <span
                    key={r.start}
                    className="inline-flex items-center gap-1.5 whitespace-nowrap"
                  >
                    <OnCallPerson contact={r.contact} />
                    <span className="text-muted-foreground">
                      {r.role}
                      {i > 0 && `, from ${when(r.start)}`}
                    </span>
                    {r.problem && (
                      <Badge variant="destructive">
                        {reasonText(r.problem)}
                      </Badge>
                    )}
                  </span>
                ))}
              </div>
            ),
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
                  Add person
                </Button>
              ),
          },
        ]}
      />
    </Section>
  )
}
