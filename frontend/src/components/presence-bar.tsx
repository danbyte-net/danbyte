import { type PresentUser } from "@/lib/api"
import { UserAvatar } from "@/components/user-avatar"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

// A discreet "who else is here" row for the global top bar. Overlapping
// initial-pucks; an editing user gets a brand-colored ring and the label turns
// brand with a live pulsing dot, so "someone is changing this" catches the eye
// without leaning on an off-palette warning color or a decorative icon.
// Renders nothing when you're alone.
export function PresenceBar({
  present,
  className,
}: {
  present: PresentUser[]
  className?: string
}) {
  if (present.length === 0) return null
  const editing = present.filter((p) => p.mode === "editing")
  const isEditing = editing.length > 0
  const label = isEditing
    ? `${editing[0].name}${editing.length > 1 ? ` +${editing.length - 1}` : ""} editing`
    : `${present.length} viewing`

  return (
    <div className={cn("flex items-center gap-2", className)}>
      <div className="flex -space-x-1.5">
        {present.slice(0, 5).map((p) => (
          <Tooltip key={p.user_id}>
            <TooltipTrigger asChild>
              <span className="inline-flex">
                <UserAvatar
                  name={p.name}
                  avatar={p.avatar}
                  id={p.user_id}
                  className={cn(
                    "ring-2 ring-background",
                    p.mode === "editing" && "ring-primary"
                  )}
                />
              </span>
            </TooltipTrigger>
            <TooltipContent side="bottom" variant="panel">
              <span className="font-medium">{p.name}</span>
              <span className="text-muted-foreground">
                {" "}
                · {p.mode === "editing" ? "editing - form open" : "viewing"}
              </span>
            </TooltipContent>
          </Tooltip>
        ))}
        {present.length > 5 && (
          <span className="flex h-6 w-6 items-center justify-center rounded-full bg-muted text-[9px] font-medium text-muted-foreground ring-2 ring-background">
            +{present.length - 5}
          </span>
        )}
      </div>
      <span
        className={cn(
          "flex items-center gap-1.5 text-[11px] whitespace-nowrap",
          isEditing ? "font-medium text-primary" : "text-muted-foreground"
        )}
      >
        {label}
      </span>
    </div>
  )
}
