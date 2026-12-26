import {
  useCollectable,
  useView,
  useWorkingSet,
  whyWrite,
} from "@/lib/change-set"
import { useOutside } from "@/components/change-sets/outside-set"
import { cn } from "@/lib/utils"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// A control that can't work in the change set the tab works in is off and says
// why, before anybody types or drops anything (docs/features/change-sets.md).
//
// Every button names the request it makes, ids left open:
//
//   <Button writes="POST /api/devices/{}/sync-from-type/" onClick={…}>
//
// and so does the one that opens a dialog which ends in it. Whether a set takes
// it is the server's answer (planning/change_set_writes.py), so most writes
// change nothing here. lib/change-set-writes.test.ts fails for a refused write
// in the app that no control names.

/** Why a request can't go into the change set, or null: it can, or the tab is
 * live. For what is no button: a drag, a shortcut, a cell edited in place. */
export function useWhyWrite(write: string | null | undefined): string | null {
  useWorkingSet()
  useView()
  useCollectable()
  return write ? whyWrite(write) : null
}

/** Around a control of any kind. `className` for one that fills its line. */
export function WriteGate({
  writes,
  className,
  children,
}: {
  writes?: string
  className?: string
  children: React.ReactNode
}) {
  return (
    <Off why={useWhyWrite(writes)} className={className}>
      {children}
    </Off>
  )
}

/** Around what a page saves by itself, when the page has no other say: a
 * settings card, the Delete in a page's header. Goes by the page. */
export function PageGate({
  className,
  children,
}: {
  className?: string
  children: React.ReactNode
}) {
  return (
    <Off why={useOutside()} className={className}>
      {children}
    </Off>
  )
}

/** Around a button that opens a form page. */
export function FormLinkGate({
  to,
  className,
  children,
}: {
  to: string
  className?: string
  children: React.ReactNode
}) {
  return (
    <Off why={useOutside(to)} className={className}>
      {children}
    </Off>
  )
}

function Off({
  why,
  className,
  children,
}: {
  why: string | null
  className?: string
  children: React.ReactNode
}) {
  if (!why) return children
  return (
    <Tooltip>
      {/* `inert` hears no pointer and takes no focus, so the wrapper does. */}
      <TooltipTrigger asChild>
        <span
          tabIndex={0}
          className={cn("inline-flex", className)}
          onClick={(e) => e.stopPropagation()}
        >
          <span inert className={cn("inline-flex opacity-50", className)}>
            {children}
          </span>
        </span>
      </TooltipTrigger>
      <TooltipContent>{why}</TooltipContent>
    </Tooltip>
  )
}
