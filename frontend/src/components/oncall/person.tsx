import { Link } from "@tanstack/react-router"
import { Mail, Phone } from "lucide-react"

import { reachNow, reasonText } from "@/lib/oncall"
import type {
  BadgeState,
  OnCallContact,
  OnCallNowTeam,
  OnCallState,
} from "@/lib/oncall"
import { telHref } from "@/lib/phone"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/** Somebody's name, to their contact page for who may open it. */
export function OnCallPerson({
  contact,
}: {
  contact: { id: string | null; name: string }
}) {
  const { canDo } = useMe()
  // A past turn keeps the name of a contact that is gone.
  if (!contact.id || !canDo("contact", "view"))
    return <span>{contact.name}</span>
  return (
    <Link to="/contacts/$id" params={{ id: contact.id }} className="link">
      {contact.name}
    </Link>
  )
}

const LOOK = {
  active: { label: "Active", variant: "success" },
  nobody: { label: "Nobody", variant: "destructive" },
  off_hours: { label: "Off hours", variant: "secondary" },
} as const satisfies Record<BadgeState, unknown>

/** Whether somebody is on call: for a team, or for all of them together. */
export function OnCallStateBadge({
  state,
}: {
  state: BadgeState | OnCallState
}) {
  const look =
    LOOK[state === "on" ? "active" : state === "gap" ? "nobody" : state]
  return <Badge variant={look.variant}>{look.label}</Badge>
}

/** Who is on call for a team now. With nobody there it says so, and why. */
export function OnCallNowPerson({
  team,
}: {
  team: Pick<OnCallNowTeam, "state" | "contact" | "reason"> &
    Partial<Pick<OnCallNowTeam, "fallback" | "uses_fallback">>
}) {
  if (team.state === "on" && team.contact)
    return <OnCallPerson contact={team.contact} />
  const gap = team.state === "gap"
  const reach =
    team.fallback &&
    reachNow({
      state: team.state,
      contact: team.contact,
      fallback: team.fallback,
      uses_fallback: !!team.uses_fallback,
    })
  return (
    <span className="inline-flex items-center gap-2">
      <OnCallStateBadge state={team.state} />
      {gap && team.reason && team.reason !== "nobody" && (
        <span className="text-muted-foreground">
          {team.contact && `${team.contact.name}: `}
          {reasonText(team.reason)}
        </span>
      )}
      {reach && (
        <span>
          <span className="text-muted-foreground">Fallback:</span>{" "}
          <OnCallPerson contact={reach} />
        </span>
      )}
    </span>
  )
}

function IconLink({
  href,
  label,
  children,
}: {
  href: string
  label: string
  children: React.ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button asChild variant="ghost" size="icon-sm">
          <a href={href} aria-label={label}>
            {children}
          </a>
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}

/** Call and mail, for whom has a number and an address. */
export function ReachButtons({ contact }: { contact: OnCallContact }) {
  return (
    <span className="flex shrink-0 items-center">
      {contact.phone && (
        <IconLink href={telHref(contact.phone)} label={`Call ${contact.name}`}>
          <Phone className="h-3.5 w-3.5" />
        </IconLink>
      )}
      {contact.email && (
        <IconLink
          href={`mailto:${contact.email}`}
          label={`Email ${contact.name}`}
        >
          <Mail className="h-3.5 w-3.5" />
        </IconLink>
      )}
    </span>
  )
}
