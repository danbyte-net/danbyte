import * as React from "react"

import type { AutomaticTag, Tag } from "@/lib/api"
import { readableText } from "@/lib/color"
import { cssColor } from "@/lib/utils"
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

/** A tag somebody set is filled, one a rule sets is an outline in the tag's colour. The
 * colours are mixed with the text's and the page's, so that pale yellow can be read on
 * white and dark blue on black. */
function outlined(color: string | undefined): React.CSSProperties {
  const c = color ? cssColor(color) : "var(--muted-foreground)"
  return {
    backgroundColor: `color-mix(in oklab, ${c} ${color ? 14 : 0}%, var(--background))`,
    borderColor: `color-mix(in oklab, ${c} ${color ? 80 : 60}%, var(--foreground))`,
    color: color
      ? `color-mix(in oklab, ${c} 40%, var(--foreground))`
      : "var(--foreground)",
  }
}

/** A tag, everywhere one is drawn. One a rule sets is an outline and says which rule
 * on hover. `asChild` with a link as the only child draws the badge as that link. */
export function TagBadge({
  tag,
  byRule = false,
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
  /** Drawn as a rule's tag, where a rule will set it. */
  byRule?: boolean
  /** An empty link element the badge becomes. */
  link?: React.ReactElement
  /** After the name: the × of a form. */
  suffix?: React.ReactNode
}) {
  const automatic = tag.automatic
  const inside = (
    <>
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
      data-automatic={automatic || byRule ? "" : undefined}
      className={className}
      style={
        automatic || byRule
          ? outlined(tag.color)
          : tag.color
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
