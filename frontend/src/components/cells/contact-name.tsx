import { Link } from "@tanstack/react-router"

import type { ContactUser } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { PersonLink, UserAvatar } from "@/components/user-avatar"

/** A contact's name linking to its page. A contact that is a Danbyte
 * account leads with the person's avatar and, with `userBadge`, a `User`
 * chip after the name. */
export function ContactName({
  contact,
  userBadge = false,
  children,
}: {
  contact: {
    id: string
    name: string
    user?: ContactUser | null
    hidden?: boolean
  }
  userBadge?: boolean
  /** Trailing marks inside the same row (a planned-change marker). */
  children?: React.ReactNode
}) {
  const user = contact.user
  if (contact.hidden) {
    return (
      <span className="inline-flex min-w-0 items-center gap-1.5">
        <UserAvatar name={contact.name} size="xs" />
        <span className="truncate">{contact.name}</span>
        {children}
      </span>
    )
  }
  return (
    <span className="inline-flex min-w-0 items-center gap-1.5">
      {user && (
        <PersonLink
          name={contact.name}
          avatar={user.avatar}
          id={user.id}
          aria-label={`${contact.name}'s page`}
          className="inline-flex"
        >
          <UserAvatar
            name={contact.name}
            avatar={user.avatar}
            id={user.id}
            size="xs"
          />
        </PersonLink>
      )}
      <Link
        to="/contacts/$id"
        params={{ id: contact.id }}
        className="link truncate font-medium"
      >
        {contact.name}
      </Link>
      {user && userBadge && <Badge variant="secondary">User</Badge>}
      {children}
    </span>
  )
}
