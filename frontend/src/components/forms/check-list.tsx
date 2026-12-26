import type { ReactNode } from "react"
import { Checkbox } from "@/components/ui/checkbox"
import { NoFieldControl } from "@/components/ui/field-control"
import { ColorBadge } from "@/components/cells/color-badge"
import { cn } from "@/lib/utils"

export interface CheckOption<V extends string | number> {
  /** Catalog colour: the row renders the object's ColorBadge instead of
   * plain text, so a role or status looks the same here as in a table. */
  color?: string | null
  value: V
  label: string
  hint?: string
  /** Shown dimmed and not to be ticked; the hint says why. */
  disabled?: boolean
  /** Shown before the label, e.g. a person's avatar. */
  icon?: ReactNode
}

/** A compact scrollable multi-select rendered as a checkbox list. Used by the
 * RBAC forms for groups / tenants / users / object-types. */
export function CheckList<V extends string | number>({
  options,
  value,
  onChange,
  className,
  empty = "Nothing to pick.",
}: {
  options: CheckOption<V>[]
  value: V[]
  onChange: (next: V[]) => void
  className?: string
  empty?: string
}) {
  const set = new Set(value)
  const toggle = (v: V) => {
    const next = new Set(set)
    if (next.has(v)) next.delete(v)
    else next.add(v)
    onChange([...next])
  }
  if (options.length === 0)
    return <p className="text-xs text-muted-foreground">{empty}</p>
  return (
    <div
      className={cn(
        "max-h-56 overflow-auto rounded-md border border-border p-1",
        className
      )}
    >
      {options.map((o) => (
        <label
          key={String(o.value)}
          className={cn(
            "flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-[13px] hover:bg-muted/50",
            o.disabled && "cursor-not-allowed opacity-50"
          )}
        >
          {/* Each box is named by its own row; a surrounding Field's id
              would otherwise land on every one of them. */}
          <NoFieldControl>
            <Checkbox
              checked={set.has(o.value)}
              disabled={o.disabled}
              onCheckedChange={() => toggle(o.value)}
            />
          </NoFieldControl>
          {o.icon}
          {o.color ? (
            <span className="flex-1 truncate">
              <ColorBadge name={o.label} color={o.color} />
            </span>
          ) : (
            <span className="flex-1 truncate">{o.label}</span>
          )}
          {o.hint && (
            <span className="text-[11px] text-muted-foreground">{o.hint}</span>
          )}
        </label>
      ))}
    </div>
  )
}
