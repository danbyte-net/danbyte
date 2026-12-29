import { useId, useLayoutEffect, useRef, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { AtSign, Hash } from "lucide-react"

import { api } from "@/lib/api"
import type { UserAvatarInfo } from "@/lib/api"
import { partKey, wordsFor } from "@/lib/problem-parts"
import type { ChosenParts, PartOption } from "@/lib/problem-parts"
import { PartOptions, usePartGroups } from "@/components/problems/part-options"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover"
import { Textarea } from "@/components/ui/textarea"
import { UserAvatar } from "@/components/user-avatar"
import { cn } from "@/lib/utils"

// Mirrors the server's parser (planning/notifications.py MENTION_RE) so what
// lights up here is what actually notifies.
const MENTION_RE = /@([A-Za-z0-9_.@+-]+)/g

/** The text with @names tinted - display only, no lookup. */
export function renderWithMentions(text: string) {
  const parts = text.split(MENTION_RE)
  if (parts.length === 1) return text
  // split() with one capture group alternates [plain, name, plain, name, …].
  return parts.map((part, i) =>
    i % 2 === 1 ? (
      <span key={i} className="font-medium text-primary">
        @{part}
      </span>
    ) : (
      part
    )
  )
}

interface Nameable {
  id: number | null
  username: string
  display_name: string
  avatar?: UserAvatarInfo | null
  /** In the team of a problem. */
  team?: boolean
}

type Sign = "@" | "#"
interface Token {
  sign: Sign
  start: number
  text: string
}

/** The "@word" or "#words" the caret is in, if any. The name of a part can
 * have spaces, so that one goes on to the end of the line. */
function tokenAt(before: string, signs: string, chosen?: ChosenParts) {
  const m =
    (signs.includes("@") && /(?:^|\s)(@)([\p{L}0-9_.+-]*)$/u.exec(before)) ||
    (signs.includes("#") && /(?:^|[\s(])(#)([^#\n]{0,60})$/u.exec(before))
  if (!m) return null
  const [, sign, text] = m
  if (
    sign === "#" &&
    [...(chosen?.keys() ?? [])].some((w) => text.startsWith(w))
  )
    return null
  return { sign: sign as Sign, start: before.length - text.length - 1, text }
}

/**
 * A textarea that offers people while an "@word" is typed at the caret, and
 * parts after a "#". `people` is the endpoint that lists whom a mention
 * reaches, `parts` the one of the parts; without either this is a plain
 * textarea. A chosen part is kept in `chosen` by how it reads in the text:
 * send `withPartIds(text, chosen)`.
 */
export function MentionTextarea({
  value,
  onChange,
  people,
  parts,
  chosen,
  className,
  ...rest
}: {
  value: string
  onChange: (v: string) => void
  people?: string
  parts?: string
  chosen?: ChosenParts
} & Omit<React.ComponentProps<"textarea">, "value" | "onChange">) {
  const ref = useRef<HTMLTextAreaElement>(null)
  // Where the caret goes with the next text, before anybody types on.
  const caret = useRef<number | null>(null)
  useLayoutEffect(() => {
    if (caret.current === null) return
    ref.current?.focus()
    ref.current?.setSelectionRange(caret.current, caret.current)
    caret.current = null
  }, [value])
  const listId = useId()
  const [token, setToken] = useState<Token | null>(null)
  // Where Escape was pressed: this one stays closed while it is typed on.
  const [closed, setClosed] = useState<number | null>(null)
  const [picked, setPicked] = useState<number | null>(null)
  const signs = `${people ? "@" : ""}${parts ? "#" : ""}`
  const search = token?.sign === "@" ? token.text.toLowerCase() : ""
  const found = useQuery({
    queryKey: ["mentions", people, search],
    queryFn: () =>
      api<{ results: Nameable[] }>(
        `${people}?search=${encodeURIComponent(search)}`
      ),
    staleTime: 60_000,
    enabled: !!people && token?.sign === "@",
    placeholderData: (had) => had,
  })
  const offered = usePartGroups(
    token?.sign === "#" ? parts : undefined,
    token?.sign === "#" ? token.text : ""
  )
  const matches =
    token?.sign === "@"
      ? (found.data?.results ?? [])
          .filter((u) =>
            [u.username, ...u.display_name.split(/\s+/)].some((w) =>
              w.toLowerCase().startsWith(search)
            )
          )
          .slice(0, 6)
      : []
  const groups = token?.sign === "#" ? (offered.data ?? []) : []
  const options = groups.flatMap((g) => g.parts)
  const count = matches.length || options.length
  const open = !!token && count > 0
  // "#12" and "#3 is down" are words until one is chosen with the arrows.
  const words = token?.sign === "#" && /^\d+$|\s/.test(token.text)
  const active = Math.min(picked ?? (words ? -1 : 0), count - 1)

  const refreshToken = (next: string, at: number) => {
    const now = tokenAt(next.slice(0, at), signs, chosen)
    if (!now || now.start !== closed) setClosed(null)
    setToken(now && now.start === closed ? null : now)
    setPicked(null)
  }

  const put = (name: string) => {
    if (!token) return
    const at = ref.current?.selectionStart ?? value.length
    const said = `${token.sign}${name} `
    onChange(value.slice(0, token.start) + said + value.slice(at))
    setToken(null)
    caret.current = token.start + said.length
  }
  const putPart = (p: PartOption) => {
    if (!chosen) return
    const name = wordsFor(p, chosen)
    chosen.set(name, partKey(p))
    put(name)
  }
  /** The buttons type the sign. */
  const start = (sign: Sign) => {
    const at = ref.current?.selectionStart ?? value.length
    const before = value.slice(0, at)
    const gap = before && !/\s$/.test(before) ? " " : ""
    onChange(before + gap + sign + value.slice(at))
    setClosed(null)
    setPicked(null)
    setToken({ sign, start: at + gap.length, text: "" })
    caret.current = at + gap.length + 1
  }

  return (
    <div className="min-w-0 flex-1">
      <Popover open={open} onOpenChange={(o) => !o && setToken(null)}>
        <PopoverAnchor asChild>
          <Textarea
            {...rest}
            ref={ref}
            value={value}
            aria-autocomplete={signs ? "list" : undefined}
            aria-controls={open ? listId : undefined}
            aria-activedescendant={
              open && active >= 0 ? `${listId}-${active}` : undefined
            }
            onChange={(e) => {
              onChange(e.target.value)
              if (signs) refreshToken(e.target.value, e.target.selectionStart)
            }}
            onKeyDown={(e) => {
              if (!open) return
              if ((e.key === "Enter" || e.key === "Tab") && active >= 0) {
                if (e.ctrlKey || e.metaKey) return
                e.preventDefault()
                if (matches.length) put(matches[active].username)
                else if (offered.settled) putPart(options[active])
              } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault()
                const by = e.key === "ArrowDown" ? 1 : -1
                setPicked(
                  active < 0 && by < 0
                    ? count - 1
                    : (active + by + count) % count
                )
              } else if (e.key === "Escape") {
                // Only the list closes, not the dialog around it.
                e.preventDefault()
                e.stopPropagation()
                setClosed(token.start)
                setToken(null)
              }
            }}
            onBlur={() => setTimeout(() => setToken(null), 150)}
            className={cn("text-[13px]", className)}
          />
        </PopoverAnchor>
        <PopoverContent
          align="start"
          className={cn(
            "gap-0 p-0",
            token?.sign === "#" ? "w-[26rem]" : "w-72"
          )}
          // The caret stays in the text.
          onOpenAutoFocus={(e) => e.preventDefault()}
          onCloseAutoFocus={(e) => e.preventDefault()}
          onEscapeKeyDown={(e) => e.preventDefault()}
        >
          {matches.length > 0 ? (
            <div id={listId} role="listbox" aria-label="People" className="p-1">
              {matches.map((u, i) => (
                <div
                  key={u.username}
                  id={`${listId}-${i}`}
                  role="option"
                  aria-selected={i === active}
                  className={cn(
                    "flex w-full cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-left text-[13px] hover:bg-muted",
                    i === active && "bg-muted"
                  )}
                  onMouseDown={(e) => {
                    e.preventDefault()
                    put(u.username)
                  }}
                >
                  <UserAvatar
                    name={u.display_name}
                    avatar={u.avatar}
                    id={u.id}
                    size="xs"
                  />
                  <span className="font-medium">{u.display_name}</span>
                  {u.team && <Badge variant="secondary">Team</Badge>}
                  {u.display_name !== u.username && (
                    <span className="ml-auto text-muted-foreground">
                      @{u.username}
                    </span>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <PartOptions
              id={listId}
              groups={groups}
              active={active}
              onPick={putPart}
            />
          )}
        </PopoverContent>
      </Popover>
      {parts && (
        <div className="mt-1.5 flex gap-1.5">
          <Button
            type="button"
            size="xs"
            variant="outline"
            disabled={rest.disabled}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => start("#")}
          >
            <Hash className="h-3.5 w-3.5" /> Add part
          </Button>
          {people && (
            <Button
              type="button"
              size="xs"
              variant="outline"
              disabled={rest.disabled}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => start("@")}
            >
              <AtSign className="h-3.5 w-3.5" /> Add person
            </Button>
          )}
        </div>
      )}
    </div>
  )
}
