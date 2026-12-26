import { Check } from "lucide-react"
import type { LucideIcon } from "lucide-react"

import { cn } from "@/lib/utils"

export interface WizardStepItem {
  key: string
  label: string
  icon: LucideIcon
}

/** The step list of a wizard's left rail (setup, blueprint deploy, import
 * setup): done steps can be gone back to, later ones only through the
 * wizard's own Continue. */
export function WizardSteps({
  steps,
  index,
  onGo,
  disabled,
  label,
  className,
}: {
  steps: readonly WizardStepItem[]
  /** The current step; `steps.length` when all are done. */
  index: number
  onGo: (i: number) => void
  /** Blocks going back, e.g. while saving. */
  disabled?: boolean
  /** The list's accessible name, e.g. "Setup steps". */
  label: string
  className?: string
}) {
  return (
    <ol className={cn("space-y-1", className)} aria-label={label}>
      {steps.map((s, i) => {
        const state = i < index ? "done" : i === index ? "current" : "upcoming"
        const Icon = s.icon
        return (
          <li key={s.key}>
            <button
              type="button"
              disabled={state !== "done" || disabled}
              onClick={() => onGo(i)}
              aria-current={state === "current" ? "step" : undefined}
              className={cn(
                "flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left text-sm whitespace-nowrap transition-colors outline-none",
                "focus-visible:ring-2 focus-visible:ring-ring",
                state === "current" &&
                  "bg-background font-medium text-foreground ring-1 ring-border",
                state === "done" && "text-foreground hover:bg-background/60",
                state === "upcoming" && "text-muted-foreground"
              )}
            >
              <span
                className={cn(
                  "flex size-5 shrink-0 items-center justify-center rounded-md border",
                  state === "done" &&
                    "border-primary bg-primary text-primary-foreground",
                  state === "current" && "border-primary text-primary",
                  state === "upcoming" && "border-border"
                )}
              >
                {state === "done" ? (
                  <Check className="size-3" />
                ) : (
                  <Icon className="size-3" />
                )}
              </span>
              {s.label}
            </button>
          </li>
        )
      })}
    </ol>
  )
}
