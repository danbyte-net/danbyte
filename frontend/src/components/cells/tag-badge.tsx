import * as React from "react"
import { Sparkles } from "lucide-react"

import type { AutomaticTag, Tag } from "@/lib/api"
import { readableText } from "@/lib/color"
import { cn, cssColor } from "@/lib/utils"
import { timeAgo } from "@/components/cells/time-ago"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/** Which rule set a tag, and when: "Added by rule No TeamViewer, 2h ago". */
export function automaticText(a: AutomaticTag): string {
  const names = a.rules.map((r) => r.name).join(", ")
  return `Added by ${a.rules.length === 1 ? "rule" : "rules"} ${names}, ${timeAgo(a.since)}`
}

/** The mark of a tag a rule sets: Sparkles in a small square inside the badge. The
 * one place the icon is named. */
function AutomaticMark() {
  return (
    <span
      aria-hidden
      data-testid="automatic-mark"
      className="inline-flex size-3.5 shrink-0 items-center justify-center rounded-[3px] bg-current/16"
    >
      <Sparkles className="size-2.5" strokeWidth={2.25} />
    </span>
  )
}

/** A tag, everywhere one is drawn. One a rule sets carries its mark and says which rule
 * on hover. `asChild` with a link as the only child draws the badge as that link. */
export function TagBadge({
  tag,
  link,
  suffix,
  className,
  ...props
}: Omit<
  React.ComponentProps<typeof Badge>,
  "children" | "variant" | "asChild"
> & {
  tag: Pick<Tag, "name" | "color"> &
    Partial<Pick<Tag, "text_color" | "automatic">>
  /** An empty link element the badge becomes. */
  link?: React.ReactElement
  /** After the name: the × of a form. */
  suffix?: React.ReactNode
}) {
  const automatic = tag.automatic
  const inside = (
    <>
      {automatic && <AutomaticMark />}
      {tag.name}
      {automatic && (
        <span className="sr-only">. {automaticText(automatic)}</span>
      )}
      {suffix}
    </>
  )
  const badge = (
    <Badge
      variant="secondary"
      asChild={!!link}
      // 3 px around the square and 5 to the name; the border is the first.
      className={cn(automatic && "gap-[5px] pl-[2px]", className)}
      style={
        tag.color
          ? {
              backgroundColor: cssColor(tag.color),
              color: tag.text_color || readableText(tag.color),
            }
          : undefined
      }
      {...props}
    >
      {link ? React.cloneElement(link, undefined, inside) : inside}
    </Badge>
  )
  if (!automatic) return badge
  return (
    <Tooltip>
      <TooltipTrigger asChild>{badge}</TooltipTrigger>
      <TooltipContent>{automaticText(automatic)}</TooltipContent>
    </Tooltip>
  )
}
