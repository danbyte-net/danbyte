import { useRef, useState } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { UserAvatarInfo } from "@/lib/api"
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
}

/**
 * A textarea that offers people while an "@word" is being typed at the caret.
 * `people` is the endpoint that lists whom a mention reaches; without it this
 * is a plain textarea.
 */
export function MentionTextarea({
  value,
  onChange,
  people,
  className,
  ...rest
}: {
  value: string
  onChange: (v: string) => void
  people?: string
} & Omit<React.ComponentProps<"textarea">, "value" | "onChange">) {
  const ref = useRef<HTMLTextAreaElement>(null)
  const [token, setToken] = useState<{ start: number; text: string } | null>(
    null
  )
  const [picked, setPicked] = useState(0)
  const search = token?.text.toLowerCase() ?? ""
  const found = useQuery({
    queryKey: ["mentions", people, search],
    queryFn: () =>
      api<{ results: Nameable[] }>(
        `${people}?search=${encodeURIComponent(search)}`
      ),
    staleTime: 60_000,
    enabled: !!people && !!token,
    placeholderData: (had) => had,
  })
  const matches = token
    ? (found.data?.results ?? [])
        .filter((u) =>
          [u.username, ...u.display_name.split(/\s+/)].some((w) =>
            w.toLowerCase().startsWith(search)
          )
        )
        .slice(0, 6)
    : []

  const refreshToken = (next: string, caret: number) => {
    // The live token is the "@word" the caret is sitting in, if any.
    const m = /(^|\s)@([\p{L}0-9_.+-]*)$/u.exec(next.slice(0, caret))
    setToken(m ? { start: caret - m[2].length - 1, text: m[2] } : null)
    setPicked(0)
  }

  const pick = (username: string) => {
    if (!token) return
    const caret = ref.current?.selectionStart ?? value.length
    onChange(`${value.slice(0, token.start)}@${username} ${value.slice(caret)}`)
    setToken(null)
    requestAnimationFrame(() => {
      const pos = token.start + username.length + 2
      ref.current?.focus()
      ref.current?.setSelectionRange(pos, pos)
    })
  }

  return (
    <div className="relative min-w-0 flex-1">
      <Textarea
        {...rest}
        ref={ref}
        value={value}
        onChange={(e) => {
          onChange(e.target.value)
          if (people) refreshToken(e.target.value, e.target.selectionStart)
        }}
        onKeyDown={(e) => {
          if (!token || !matches.length) return
          if (e.key === "Enter" || e.key === "Tab") {
            e.preventDefault()
            pick(matches[Math.min(picked, matches.length - 1)].username)
          } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault()
            const by = e.key === "ArrowDown" ? 1 : matches.length - 1
            setPicked((picked + by) % matches.length)
          } else if (e.key === "Escape") {
            // Only the list closes, not the dialog around it.
            e.preventDefault()
            e.stopPropagation()
            setToken(null)
          }
        }}
        onBlur={() => setTimeout(() => setToken(null), 150)}
        className={cn("text-[13px]", className)}
      />
      {token && matches.length > 0 && (
        <div className="absolute top-full left-0 z-10 mt-1 w-72 rounded-md border border-border bg-popover p-1 shadow-md">
          {matches.map((u, i) => (
            <button
              key={u.username}
              type="button"
              className={cn(
                "flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-[13px] hover:bg-muted",
                i === picked && "bg-muted"
              )}
              onMouseDown={(e) => {
                e.preventDefault()
                pick(u.username)
              }}
            >
              <UserAvatar
                name={u.display_name}
                avatar={u.avatar}
                id={u.id}
                size="xs"
              />
              <span className="font-medium">{u.display_name}</span>
              {u.display_name !== u.username && (
                <span className="ml-auto text-muted-foreground">
                  @{u.username}
                </span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
