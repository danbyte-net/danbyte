import { useEffect, useRef, useState } from "react"
import { Send } from "lucide-react"

import type { ProblemPerson } from "@/lib/problems"
import { cn } from "@/lib/utils"
import { OnCallAvatar } from "@/components/oncall/person"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { useMoment } from "./use-problems"

export interface ChatLine {
  id: string
  at: string | null
  /** Empty: something that happened, as a line in the middle. */
  who?: ProblemPerson
  /** The reader wrote it: on the right. */
  mine?: boolean
  text: string
  /** Beside the name, such as who is affected. */
  about?: React.ReactNode
}

const same = (a: ChatLine | undefined, b: ChatLine) =>
  !!a?.who &&
  !!b.who &&
  !b.about &&
  !!a.mine === !!b.mine &&
  a.who.id === b.who.id &&
  a.who.name === b.who.name

/** Who wrote what: the reader on the right, everybody else on the left. */
export function Chat({
  lines,
  className,
}: {
  lines: ChatLine[]
  className?: string
}) {
  const moment = useMoment()
  const box = useRef<HTMLUListElement>(null)
  const last = lines.at(-1)?.id
  // The newest is what one reads first. Only this box scrolls, not the page.
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight
  }, [last])
  return (
    <ul
      ref={box}
      tabIndex={0}
      aria-label="Messages"
      aria-live="polite"
      className={cn("flex flex-col overflow-y-auto text-[13px]", className)}
    >
      {lines.map((l, i) => {
        if (!l.who)
          return (
            <li
              key={l.id}
              className="my-2 text-center text-xs text-muted-foreground"
            >
              {l.text}
              {l.at && <span className="num"> {moment(l.at)}</span>}
            </li>
          )
        const goesOn = same(lines[i - 1], l)
        return (
          <li
            key={l.id}
            data-mine={l.mine || undefined}
            className={cn(
              "flex items-start gap-2",
              l.mine && "flex-row-reverse",
              i > 0 && (goesOn ? "mt-1" : "mt-3")
            )}
          >
            <span className="w-6 shrink-0">
              {!goesOn && <OnCallAvatar contact={l.who} size="md" />}
            </span>
            <div
              className={cn(
                "flex max-w-[80%] min-w-0 flex-col",
                l.mine ? "items-end" : "items-start"
              )}
            >
              {!goesOn && (
                <p className="mb-1 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
                  <span className="font-medium text-foreground">
                    {l.mine ? "You" : l.who.name}
                  </span>
                  {l.about}
                  {l.at && <span className="num">{moment(l.at)}</span>}
                </p>
              )}
              <p
                className={cn(
                  "rounded-lg border px-3 py-1.5 wrap-anywhere whitespace-pre-line",
                  l.mine
                    ? "border-primary/30 bg-primary/15"
                    : "border-border bg-muted"
                )}
              >
                {l.text}
              </p>
            </div>
          </li>
        )
      })}
    </ul>
  )
}

/** Enter sends, Shift and Enter is a new line. The text stays when it could
 * not be sent. */
export function ChatBox({
  label,
  onSend,
  busy,
  children,
}: {
  label: string
  onSend: (text: string, sent: () => void) => void
  busy: boolean
  /** More buttons, on the left. */
  children?: React.ReactNode
}) {
  const [text, setText] = useState("")
  const send = () => {
    if (text.trim() && !busy) onSend(text.trim(), () => setText(""))
  }
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault()
        send()
      }}
    >
      <Textarea
        aria-label={label}
        placeholder={`${label}…`}
        rows={2}
        className="resize-none text-[13px]"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault()
            send()
          }
        }}
      />
      <div className="flex flex-wrap items-center gap-2">
        {children}
        <Button
          type="submit"
          size="sm"
          className="ml-auto"
          disabled={!text.trim() || busy}
        >
          <Send />
          {busy ? "Sending…" : "Send"}
        </Button>
      </div>
    </form>
  )
}
