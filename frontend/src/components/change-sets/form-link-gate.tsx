import { useOutside } from "@/components/change-sets/outside-set"
import { cn } from "@/lib/utils"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/** Around every button that opens a form (components/ui/button.tsx): off, with
 * the reason, while the tab works in a change set that can't take what the
 * form saves. So nobody fills in a form to hear it from Save. */
export function FormLinkGate({
  to,
  className,
  children,
}: {
  to: string
  className?: string
  children: React.ReactNode
}) {
  const why = useOutside(to)
  if (!why) return children
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span tabIndex={0} className={cn("inline-flex", className)}>
          <span inert className="inline-flex opacity-50">
            {children}
          </span>
        </span>
      </TooltipTrigger>
      <TooltipContent>{why}</TooltipContent>
    </Tooltip>
  )
}
