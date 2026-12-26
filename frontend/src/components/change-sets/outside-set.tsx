import { createContext, useContext } from "react"

import {
  useCollectable,
  useView,
  useWorkingSet,
  whyOutside,
  whyPageOutside,
} from "@/lib/change-set"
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
  const view = useView()
  if (!set && !view?.readOnly) return children(false)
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

const OutsideType = createContext<string | null>(null)

/** What `children` add and edit is of this type, whatever page they are on:
 * the checks on an address. Gates inside it follow the type. */
export function OfType({
  type,
  children,
}: {
  type: string
  children: React.ReactNode
}) {
  return <OutsideType.Provider value={type}>{children}</OutsideType.Provider>
}

/** Why a change set doesn't take what is saved here - by the form at `to`, or
 * by the part of the page this is in - or null. */
export function useOutside(to?: string): string | null {
  const set = useWorkingSet()
  const view = useView()
  useCollectable()
  const type = useContext(OutsideType)
  if (!set && !view?.readOnly) return null
  if (to) return whyPageOutside(to)
  return type ? whyOutside(type) : whyPageOutside(window.location.pathname)
}

/** Its buttons off, the reason in the tooltip, while the tab works in a change
 * set that doesn't take what they make. Live, only its children. */
export function OutsideGate({
  type,
  why: said,
  className,
  children,
}: {
  /** Said here when no `OfType` around it does. */
  type?: string
  /** A reason of the row's own: it is on a server. */
  why?: string | null
  className?: string
  children: React.ReactNode
}) {
  const here = useOutside()
  const why = said || (type ? whyOutside(type) : here)
  if (!why || !children) return children
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span tabIndex={0} className={cn("inline-flex", className)}>
          <span
            inert
            className="inline-flex items-center gap-[inherit] opacity-50"
          >
            {children}
          </span>
        </span>
      </TooltipTrigger>
      <TooltipContent>{why}</TooltipContent>
    </Tooltip>
  )
}
