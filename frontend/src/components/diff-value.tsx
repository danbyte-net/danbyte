import type { ReactNode } from "react"

import { cn } from "@/lib/utils"

/** A value as it was, in a before and after. */
export const DIFF_OLD = "text-red-600 line-through dark:text-red-400"
/** The value it becomes. */
export const DIFF_NEW = "text-emerald-600 dark:text-emerald-400"

/** `Active → Offline`; an empty side says so. */
export function DiffValues({
  from,
  to,
  className,
}: {
  from: ReactNode
  to: ReactNode
  className?: string
}) {
  const empty = <span className="text-muted-foreground">empty</span>
  return (
    <span className={cn("break-words", className)}>
      {from ? <span className={DIFF_OLD}>{from}</span> : empty}
      <span className="text-muted-foreground"> → </span>
      {to ? <span className={DIFF_NEW}>{to}</span> : empty}
    </span>
  )
}
