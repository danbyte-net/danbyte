import { UserRound } from "lucide-react"

import type { UserAvatarInfo } from "@/lib/api"
import { ANOTHER_USER } from "@/lib/people"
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
 * avatar every surface uses; the colour comes from `avatar.color`, else it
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

/** A person's name with their avatar before it, for table cells and
 * bylines. Without avatar info (system, a deleted account) only the name. */
export function UserName({
  name,
  avatar,
  id,
  className,
}: {
  name: string
  avatar?: UserAvatarInfo | null
  id?: number | string | null
  className?: string
}) {
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-1.5", className)}>
      {avatar && <UserAvatar name={name} avatar={avatar} id={id} size="xs" />}
      <span className="min-w-0 truncate">{name}</span>
    </span>
  )
}
