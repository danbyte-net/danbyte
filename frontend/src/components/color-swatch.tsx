import { cn, cssColor } from "@/lib/utils"

/** A cable's color as a small square, beside its name. */
export function ColorSwatch({
  color,
  className,
}: {
  color: string
  className?: string
}) {
  return (
    <span
      aria-hidden
      className={cn(
        "inline-block h-3 w-3 shrink-0 rounded-[3px] border border-border",
        className
      )}
      style={{ backgroundColor: cssColor(color) }}
    />
  )
}
