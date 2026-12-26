import { useQueryClient } from "@tanstack/react-query"

import { versionOf, wroteVersion } from "@/lib/api"
import type { PresencePayload } from "@/lib/api"
import { reloadObject } from "@/lib/edit-conflict"
import { useHeld } from "@/lib/edit-hold"
import { usePresentUsers } from "@/lib/presence-context"
import { isAbout } from "@/lib/save-object"
import { Button } from "@/components/ui/button"
import { UserAvatar } from "@/components/user-avatar"

/** "Anna Holm is also editing", or null when nobody else is. */
export function alsoEditing(here: PresencePayload): string | null {
  const names = here.present
    .filter((p) => p.mode === "editing")
    .map((p) => p.name)
  const hidden = here.others?.editing ?? 0
  if (hidden === 1) names.push(names.length ? "another user" : "Another user")
  else if (hidden > 1) names.push(`${hidden} other users`)
  if (names.length === 0) return null
  const many = names.length > 1 || hidden > 1
  const list =
    names.length > 3
      ? `${names.slice(0, 2).join(", ")} and ${names.length - 2} more`
      : names.length > 1
        ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`
        : names[0]
  return `${list} ${many ? "are" : "is"} also editing`
}

/** Beside the title of an edit form: who else has it open to edit, and that
 *  they just saved. It never stops anyone from saving. */
export function EditingNotice({ id }: { id: string }) {
  const here = usePresentUsers()
  const qc = useQueryClient()
  const typed = useHeld(id)

  const saved = here.saved
  const news =
    !!saved &&
    !saved.you &&
    !wroteVersion(saved.version) &&
    !qc
      .getQueryCache()
      .findAll({ predicate: (q) => isAbout(q.queryKey, id) })
      .some((q) => versionOf(q.state.data) === saved.version)
  if (news)
    return (
      <Line
        person={saved.by}
        text={`${saved.by?.name ?? "Another user"} just saved changes`}
      >
        <Button
          type="button"
          variant="outline"
          size="xs"
          onClick={() => reloadObject(id)}
        >
          {typed ? "Drop mine and reload" : "Reload"}
        </Button>
      </Line>
    )

  const text = alsoEditing(here)
  if (!text) return null
  const first = here.present.find((p) => p.mode === "editing")
  return <Line person={first && { ...first, id: first.user_id }} text={text} />
}

function Line({
  person,
  text,
  children,
}: {
  person?: {
    id: number | string
    name: string
    avatar?: React.ComponentProps<typeof UserAvatar>["avatar"]
  } | null
  text: string
  children?: React.ReactNode
}) {
  return (
    <p
      role="status"
      className="flex h-6 items-center gap-2 text-[13px] whitespace-nowrap text-muted-foreground"
    >
      {person && (
        <UserAvatar
          name={person.name}
          avatar={person.avatar}
          id={person.id}
          size="sm"
        />
      )}
      {text}
      {children}
    </p>
  )
}
