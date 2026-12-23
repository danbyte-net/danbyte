import { UserRound, UsersRound } from "lucide-react"

import type { PresenceMode, PresencePayload, PresentUser } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { PersonLink, UserAvatar } from "@/components/user-avatar"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

const SHOWN = 3

/** The ring says what they do: grey looks, amber edits. */
const RING: Record<PresenceMode, string> = {
  viewing: "ring-zinc-300 dark:ring-zinc-600",
  editing: "ring-amber-500",
}
const ringed = (mode: PresenceMode) =>
  cn("ring-2 ring-offset-1 ring-offset-background", RING[mode])

// Who else has this object open, in the global top bar: their pictures and
// nothing more. Renders nothing when you're alone.
export function PresenceBar({
  here,
  className,
}: {
  here: PresencePayload
  className?: string
}) {
  const { formatTime } = useDateFormat()
  const { present } = here
  const hidden = here.others ?? { count: 0, editing: 0 }
  if (present.length === 0 && hidden.count === 0) return null

  const says = (p: PresentUser) =>
    `${p.name} is ${p.mode}` +
    (p.since
      ? `, since ${formatTime(new Date(p.since * 1000).toISOString())}`
      : "")
  const rest = present.slice(SHOWN)

  return (
    <div className={cn("flex items-center gap-2 px-0.5", className)}>
      {present.slice(0, SHOWN).map((p) => (
        <Face key={p.user_id} says={[says(p)]}>
          <PersonLink
            name={p.name}
            avatar={p.avatar}
            id={p.user_id}
            aria-label={p.name}
          >
            <UserAvatar
              name={p.name}
              avatar={p.avatar}
              id={p.user_id}
              className={ringed(p.mode)}
            />
          </PersonLink>
        </Face>
      ))}
      {rest.length > 0 && (
        <Face says={rest.map(says)}>
          <span
            className={cn(
              "flex size-6 items-center justify-center rounded-full bg-muted text-[10px] font-medium text-muted-foreground",
              ringed(
                rest.some((p) => p.mode === "editing") ? "editing" : "viewing"
              )
            )}
          >
            +{rest.length}
          </span>
        </Face>
      )}
      {hidden.count > 0 && (
        <Face says={[hiddenSays(hidden)]}>
          <span
            className={cn(
              "flex h-6 min-w-6 items-center justify-center gap-0.5 rounded-full bg-muted text-muted-foreground",
              hidden.count > 1 && "px-1.5",
              ringed(hidden.editing > 0 ? "editing" : "viewing")
            )}
          >
            {hidden.count > 1 ? (
              <>
                <UsersRound className="size-3.5" />
                <span className="text-[10px] font-medium">{hidden.count}</span>
              </>
            ) : (
              <UserRound className="size-3.5" />
            )}
          </span>
        </Face>
      )}
    </div>
  )
}

export function hiddenSays({
  count,
  editing,
}: {
  count: number
  editing: number
}): string {
  if (count === 1) return `Another user is ${editing ? "editing" : "viewing"}`
  if (editing === 0) return `${count} other users are viewing`
  if (editing === count) return `${count} other users are editing`
  return `${count} other users, ${editing} editing`
}

function Face({
  says,
  children,
}: {
  says: string[]
  children: React.ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          className="inline-flex rounded-full"
          role="img"
          aria-label={says.join("; ")}
        >
          {children}
        </span>
      </TooltipTrigger>
      <TooltipContent side="bottom">
        {says.map((s) => (
          <p key={s}>{s}</p>
        ))}
      </TooltipContent>
    </Tooltip>
  )
}
