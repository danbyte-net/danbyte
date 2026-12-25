import type { ReactNode } from "react"

import { cn } from "@/lib/utils"

/** Fields that the server would refuse to change, with the reason under them.
 * A form with several of these says `why` once. */
export function LockedFields({
  locked,
  why,
  className,
  children,
}: {
  locked: boolean
  why?: string
  className?: string
  children: ReactNode
}) {
  return (
    <div className="grid gap-2">
      <fieldset
        disabled={locked}
        className={cn("min-w-0", locked && "opacity-60", className)}
      >
        {children}
      </fieldset>
      {locked && why && <p className="text-xs text-muted-foreground">{why}</p>}
    </div>
  )
}
