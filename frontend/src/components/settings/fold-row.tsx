import { useState } from "react"
import { ChevronRight } from "lucide-react"

import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

/** One line of a list in a `flush` card. The line opens what is under it;
 * `trailing` (a date, a button) stays outside the part that opens. */
export function FoldRow({
  label,
  trailing,
  defaultOpen = false,
  children,
}: {
  label: React.ReactNode
  trailing?: React.ReactNode
  defaultOpen?: boolean
  /** Without it the line opens nothing and has no arrow. */
  children?: React.ReactNode
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <div>
      <div className="flex min-h-11 items-center gap-3 px-4 py-1.5 text-[13px]">
        {children ? (
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
            className="flex min-w-0 flex-1 items-center gap-2 text-left"
          >
            <ChevronRight
              className={cn(
                "size-3.5 shrink-0 text-muted-foreground transition-transform",
                open && "rotate-90"
              )}
            />
            {label}
          </button>
        ) : (
          <div className="flex min-w-0 flex-1 items-center gap-2 pl-5.5">
            {label}
          </div>
        )}
        {trailing}
      </div>
      {open && children && <div className="px-4 pb-3 pl-9.5">{children}</div>}
    </div>
  )
}

/** The first `few` rows of a list, and a button for the rest. */
export function FirstRows<T>({
  rows,
  few = 5,
  children,
}: {
  rows: T[]
  few?: number
  children: (row: T, index: number) => React.ReactNode
}) {
  const [all, setAll] = useState(false)
  // One more is shorter than the button.
  const cut = !all && rows.length > few + 1
  return (
    <div className="divide-y divide-border">
      {(cut ? rows.slice(0, few) : rows).map(children)}
      {cut && (
        <div className="px-4 py-2">
          <Button
            size="sm"
            variant="ghost"
            className="-ml-2"
            onClick={() => setAll(true)}
          >
            Show all {rows.length}
          </Button>
        </div>
      )}
    </div>
  )
}
