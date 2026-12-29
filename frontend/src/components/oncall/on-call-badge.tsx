import { useState } from "react"
import { Link } from "@tanstack/react-router"

import { badgeState, openWorkText, reachNow, sortNow } from "@/lib/oncall"
import type { OnCallNowTeam } from "@/lib/oncall"
import { useMe } from "@/lib/use-me"
import { ColorBadge } from "@/components/cells/color-badge"
import { PhoneLink } from "@/components/cells/phone-link"
import { Button } from "@/components/ui/button"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import {
  AwayBadge,
  OnCallPerson,
  OnCallStateBadge,
  ReachButtons,
} from "./person"
import { useOnCallNow, useWhen } from "./use-oncall"

/** Teams the pop-up lists; the page has them all. */
const SHOWN = 5

/** The top bar's word on whether somebody is on call, and who, one press
 * away. Not there for who may not see teams, without a team, or when the
 * tenant turned it off. */
export function OnCallBadge() {
  const { canDo } = useMe()
  const { data } = useOnCallNow()
  const [open, setOpen] = useState(false)
  const state = canDo("oncallteam", "view") ? badgeState(data) : null
  if (!state || !data) return null
  const work = openWorkText(data.open_work)
  return (
    // Not there on a narrow header. Else, without room beside the search, it
    // wraps onto a second line, which this one-line box clips, as the badges
    // on the left do.
    <div className="hidden h-8 min-w-0 flex-wrap items-center justify-end overflow-clip @xl:flex">
      <span aria-hidden className="h-8" />
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button variant="ghost" size="sm" className="shrink-0 gap-1.5 px-2">
            On-call
            <OnCallStateBadge state={state} />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="end" className="w-88 gap-0 p-0">
          <div className="border-b border-border px-3 py-2 text-[12px] font-semibold">
            On call now
          </div>
          <ul>
            {sortNow(data.teams)
              .slice(0, SHOWN)
              .map((t) => (
                <TeamRow key={t.id} team={t} />
              ))}
          </ul>
          {work && (
            <div className="border-t border-border px-3 py-2 text-[13px]">
              <Link
                to="/on-call"
                search={{ tab: "work" } as never}
                className="link"
                onClick={() => setOpen(false)}
              >
                {work}
              </Link>
            </div>
          )}
          <div className="border-t border-border p-2">
            <Button
              asChild
              variant="secondary"
              size="sm"
              className="w-full"
              onClick={() => setOpen(false)}
            >
              <Link to="/on-call" search={{ tab: "schedule" } as never}>
                See all
              </Link>
            </Button>
          </div>
        </PopoverContent>
      </Popover>
    </div>
  )
}

function TeamRow({ team }: { team: OnCallNowTeam }) {
  const when = useWhen()
  const reach = reachNow(team)
  const on = team.state === "on"
  return (
    <li className="flex min-h-14 items-center gap-2 border-b border-border px-3 py-2 last:border-b-0">
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex min-w-0 items-center gap-2">
          <ColorBadge name={team.name} color={team.color} />
          {on ? (
            team.contact && (
              <span className="min-w-0 text-[13px] font-medium">
                <OnCallPerson contact={team.contact} link={false} />
              </span>
            )
          ) : (
            <OnCallStateBadge state={team.state} />
          )}
        </div>
        {team.away && <AwayBadge contact={team.away} />}
        {!on && reach && !team.uses_standby && (
          <p className="truncate text-xs">Fallback: {reach.name}</p>
        )}
        {reach?.phone && (
          <p className="truncate text-xs">
            <PhoneLink phone={reach.phone} />
          </p>
        )}
        {team.standby && (
          <p className="truncate text-xs">Standby: {team.standby.name}</p>
        )}
        {team.end && (
          <p className="truncate text-xs text-muted-foreground">
            Until {when(team.end)}
            {team.rotation && `, ${team.rotation}`}
            {team.cover?.instead_of && `, for ${team.cover.instead_of.name}`}
          </p>
        )}
      </div>
      {reach && <ReachButtons contact={reach} />}
    </li>
  )
}
