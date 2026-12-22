import { useWorkingSet } from "@/lib/change-set"
import { cn } from "@/lib/utils"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/**
 * The way into something a change set can't hold: a note, an image, an import.
 * While the tab works in a set, `children` is asked for its disabled form and
 * the tooltip says why - before anybody fills anything in. The server refuses
 * the save in any case.
 */
export function OutsideSet({
  what,
  className,
  children,
}: {
  /** What can't be added: "Notes", "Images". */
  what: string
  className?: string
  children: (blocked: boolean) => React.ReactNode
}) {
  const set = useWorkingSet()
  if (!set) return children(false)
  return (
    <Tooltip>
      {/* A disabled control hears no pointer, so the wrapper does. */}
      <TooltipTrigger asChild>
        <span tabIndex={0} className={cn("inline-flex", className)}>
          {children(true)}
        </span>
      </TooltipTrigger>
      <TooltipContent>{what} can’t go into a change set</TooltipContent>
    </Tooltip>
  )
}
