import { Link } from "@tanstack/react-router"
import { Mail, Phone } from "lucide-react"

import { reachNow, reasonText } from "@/lib/oncall"
import type {
  BadgeState,
  OnCallContact,
  OnCallMember,
  OnCallNowTeam,
  OnCallState,
} from "@/lib/oncall"
import type { UserAvatarInfo } from "@/lib/api"
import { telHref } from "@/lib/phone"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { UserAvatar } from "@/components/user-avatar"
import type { UserAvatarSize } from "@/components/user-avatar"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

interface Named {
  id: string | null
  name: string
  avatar?: UserAvatarInfo | null
}

/** Their picture, or their initials: also for somebody without an account. */
export function OnCallAvatar({
  contact,
  size = "xs",
  className,
}: {
  contact: Named
  size?: UserAvatarSize
  className?: string
}) {
  return (
    <UserAvatar
      name={contact.name}
      avatar={contact.avatar}
      id={contact.id}
      size={size}
      className={className}
    />
  )
}

/** Somebody with their avatar, the name to their contact page for who may
 * open it. */
export function OnCallPerson({
  contact,
  link = true,
  avatar = true,
}: {
  contact: Named
  /** Off where a larger one stands beside the name. */
  avatar?: boolean
  /** Off inside anything that is itself clicked. */
  link?: boolean
}) {
  const { canDo } = useMe()
  return (
    <span className="inline-flex max-w-full min-w-0 items-center gap-1.5 align-middle">
      {avatar && <OnCallAvatar contact={contact} />}
      {/* A past turn keeps the name of a contact that is gone. */}
      {link && contact.id && canDo("contact", "view") ? (
        <Link
          to="/contacts/$id"
          params={{ id: contact.id }}
          className="link truncate"
        >
          {contact.name}
        </Link>
      ) : (
        <span className="truncate">{contact.name}</span>
      )}
    </span>
  )
}

/** The people of a rotation in their order, each with a standby. */
export function OnCallMembers({
  members,
}: {
  members: readonly OnCallMember[]
}) {
  return (
    <span className="inline-flex flex-wrap items-center gap-x-4 gap-y-1">
      {members.map((m) => (
        <span key={m.id} className="inline-flex items-center gap-1.5">
          <OnCallPerson contact={m} />
          {m.standby && (
            <>
              <span className="text-muted-foreground">standby</span>
              <OnCallPerson contact={m.standby} />
            </>
          )}
        </span>
      ))}
    </span>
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

/** "for Per Dahl", while somebody took over from them. */
export function InsteadOf({ cover }: Pick<OnCallNowTeam, "cover">) {
  return cover?.instead_of ? (
    <span className="font-normal text-muted-foreground">
      for {cover.instead_of.name}
    </span>
  ) : null
}

/** Whose turn it is by the plan, while somebody else gets the alerts. */
export function AwayBadge({ contact }: { contact: Named }) {
  return (
    <Badge variant="secondary" className="max-w-full">
      <span className="truncate">{contact.name} is away</span>
    </Badge>
  )
}

/** Who is on call for a team now. With nobody there it says so, and why. */
export function OnCallNowPerson({
  team,
}: {
  team: Pick<OnCallNowTeam, "state" | "contact" | "reason"> &
    Partial<
      Pick<
        OnCallNowTeam,
        | "fallback"
        | "uses_fallback"
        | "standby"
        | "uses_standby"
        | "cover"
        | "away"
      >
    >
}) {
  if (team.state === "on" && team.contact)
    return (
      <span className="inline-flex min-w-0 flex-wrap items-center gap-x-1.5">
        <OnCallPerson contact={team.contact} />
        <InsteadOf cover={team.cover} />
        {team.away && <AwayBadge contact={team.away} />}
      </span>
    )
  const gap = team.state === "gap"
  const reach =
    team.fallback &&
    reachNow({
      state: team.state,
      contact: team.contact,
      fallback: team.fallback,
      uses_fallback: !!team.uses_fallback,
      standby: team.standby,
      uses_standby: team.uses_standby,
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
          <span className="text-muted-foreground">
            {team.uses_standby ? "Standby:" : "Fallback:"}
          </span>{" "}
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
