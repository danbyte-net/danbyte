import { Link } from "@tanstack/react-router"
import { UserRound } from "lucide-react"

import type { UserAvatarInfo } from "@/lib/api"
import { ANOTHER_USER } from "@/lib/people"
import { usePeoplePages } from "@/lib/people-pages"
import {
  AVATAR_CLASSES,
  defaultAvatarColor,
  initials,
  isAvatarColor,
} from "@/lib/avatar"
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar"
import { cn } from "@/lib/utils"

const SIZES = {
  xs: "size-4 text-[7px]",
  sm: "size-5 text-[8px]",
  md: "size-6 text-[9px]",
  lg: "size-8 text-xs",
} as const

export type UserAvatarSize = keyof typeof SIZES

/** A person: their picture, or their initials on their colour. The one
 * avatar every surface uses. Only a picture: most sit in pickers and buttons,
 * so `UserName` and `PersonLink` are what leads to the person; the colour comes from `avatar.color`, else it
 * is derived from `id` the way the server derives it. Somebody whose name
 * the reader may not see is a grey figure. */
export function UserAvatar({
  name,
  avatar,
  id,
  size = "md",
  className,
  fallbackClassName,
}: {
  name: string
  avatar?: UserAvatarInfo | null
  id?: number | string | null
  size?: UserAvatarSize
  className?: string
  /** Overrides the colour fill, e.g. a highlighted state. */
  fallbackClassName?: string
}) {
  if (avatar?.hidden || name === ANOTHER_USER) {
    return (
      <Avatar
        data-avatar-hidden
        className={cn(SIZES[size], "shrink-0", className)}
      >
        <AvatarFallback className="bg-muted text-muted-foreground">
          <UserRound className="size-[62%]" />
        </AvatarFallback>
      </Avatar>
    )
  }
  const color = isAvatarColor(avatar?.color)
    ? avatar.color
    : defaultAvatarColor(id)
  return (
    // Keyed on the picture: Radix keeps a loaded image's state after the
    // image goes, which would hide the initials once a picture is removed.
    <Avatar
      key={avatar?.url ?? "initials"}
      data-avatar-color={color}
      className={cn(SIZES[size], "shrink-0", className)}
    >
      {avatar?.url && <AvatarImage src={avatar.url} alt="" />}
      <AvatarFallback
        className={cn(
          "font-medium select-none",
          SIZES[size].split(" ")[1],
          AVATAR_CLASSES[color],
          fallbackClassName
        )}
      >
        {initials(name)}
      </AvatarFallback>
    </Avatar>
  )
}

/** Who a name belongs to, as far as the caller knows. */
interface Who {
  name: string
  avatar?: UserAvatarInfo | null
  id?: number | string | null
  /** For a name that comes without an id: the account's username. */
  username?: string | null
}

/** Leads to the person's page: every name of a person goes through here, in
 * most places as `UserName`. Plain text for somebody whose name the reader may
 * not see, for what is no account (system, a script, a deleted account) and
 * while the pages are switched off. */
export function PersonLink({
  name,
  avatar,
  id,
  username,
  className,
  children = name,
  ...rest
}: Who & {
  className?: string
  children?: React.ReactNode
} & Omit<React.ComponentProps<"a">, "id" | "href">) {
  const pages = usePeoplePages()
  const key = id ?? avatar?.id ?? (username ? `@${username}` : null)
  if (!pages || !key || avatar?.hidden || name === ANOTHER_USER)
    return (
      <span className={className} {...rest}>
        {children}
      </span>
    )
  return (
    <Link
      to="/people/$id"
      params={{ id: String(key) }}
      {...rest}
      className={cn("link", className)}
    >
      {children}
    </Link>
  )
}

/** A person's name with their avatar before it, for table cells and bylines,
 * leading to their page. Without avatar info only the name. `link={false}`
 * inside anything that is itself clicked: a picker's option, a button, a row
 * or card that opens something. */
export function UserName({
  name,
  avatar,
  id,
  username,
  className,
  link = true,
}: Who & {
  className?: string
  link?: boolean
}) {
  const inner = (
    <>
      {avatar && <UserAvatar name={name} avatar={avatar} id={id} size="xs" />}
      <span className="min-w-0 truncate">{name}</span>
    </>
  )
  const cls = cn("inline-flex min-w-0 items-center gap-1.5", className)
  if (!link) return <span className={cls}>{inner}</span>
  return (
    <PersonLink
      name={name}
      avatar={avatar}
      id={id}
      username={username}
      className={cls}
    >
      {inner}
    </PersonLink>
  )
}
