import { Link } from "@tanstack/react-router"

import { HIDDEN_PART } from "@/lib/problem-parts"
import type { PartView, Piece } from "@/lib/problem-parts"
import { cn } from "@/lib/utils"
import { ColorBadge } from "@/components/cells/color-badge"
import { renderWithMentions } from "@/components/mention-textarea"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { PartIcon } from "./part-icon"

/** A named part, the same wherever it stands: icon and name, the rest on
 * hover. */
export function PartLink({ part: p }: { part: PartView }) {
  const said = (
    <>
      <PartIcon kind={p.object_type} className="mr-1 inline align-[-2px]" />
      {p.where && `${p.where} `}
      {p.name}
      {p.version && ` ${p.version}`}
    </>
  )
  const [path, search] = p.url?.split("?") ?? []
  const facts: [string, React.ReactNode][] = [
    ["Connected to", p.connected],
    ["Now", p.now],
  ]
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        {path ? (
          <Link
            to={path as never}
            search={Object.fromEntries(new URLSearchParams(search)) as never}
            className="link font-medium"
          >
            {said}
          </Link>
        ) : (
          <span
            tabIndex={0}
            className={cn("font-medium", p.deleted && "text-muted-foreground")}
          >
            {said}
          </span>
        )}
      </TooltipTrigger>
      <TooltipContent variant="panel" className="flex-col items-start gap-1">
        <span className="flex items-center gap-2">
          {p.label}
          {p.status && (
            <ColorBadge name={p.status.name} color={p.status.color} />
          )}
          {p.deleted && <span className="text-muted-foreground">Deleted</span>}
        </span>
        {facts.map(
          ([label, value]) =>
            value && (
              <span key={label}>
                <span className="text-muted-foreground">{label}</span> {value}
              </span>
            )
        )}
      </TooltipContent>
    </Tooltip>
  )
}

/** The text of a note, with its parts and the people it names. */
export function NoteText({
  text,
  pieces,
  parts,
}: {
  text: string
  pieces?: Piece[]
  parts: Record<string, PartView>
}) {
  return (pieces ?? [text]).map((p, i) => {
    if (typeof p === "string")
      return <span key={i}>{renderWithMentions(p)}</span>
    const part = p.part ? parts[p.part] : undefined
    return part ? (
      <PartLink key={i} part={part} />
    ) : (
      <span key={i} className="text-muted-foreground">
        {HIDDEN_PART}
      </span>
    )
  })
}

export const hiddenText = (n: number) => `${n} more that you can't open`
