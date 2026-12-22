"use client"

import * as React from "react"
import { Checkbox as CheckboxPrimitive } from "radix-ui"

import { useFieldControlProps } from "@/components/ui/field-control"
import { cn } from "@/lib/utils"
import { CheckIcon, MinusIcon } from "lucide-react"

const MARK_SLOT = "checkbox-indicator"
const MARK =
  "grid place-content-center text-current transition-none [&>svg]:size-3.5"

function Checkbox({
  className,
  ...rest
}: React.ComponentProps<typeof CheckboxPrimitive.Root>) {
  const props = useFieldControlProps(rest)
  return (
    <CheckboxPrimitive.Root
      data-slot="checkbox"
      className={cn(
        "peer relative flex size-4 shrink-0 items-center justify-center rounded-[4px] border border-input shadow-xs transition-shadow outline-none group-has-disabled/field:opacity-50 after:absolute after:-inset-x-3 after:-inset-y-2 focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 aria-invalid:aria-checked:border-primary data-[state=indeterminate]:border-primary data-[state=indeterminate]:bg-primary data-[state=indeterminate]:text-primary-foreground dark:bg-input/30 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40 dark:data-[state=indeterminate]:bg-primary data-checked:border-primary data-checked:bg-primary data-checked:text-primary-foreground dark:data-checked:bg-primary",
        className
      )}
      {...props}
    >
      {/* A controlled box draws its own mark. The primitive's Indicator asks
          the browser for its computed style as it mounts, one layout per box:
          a third of a second when a thousand rows are ticked at once. */}
      {props.checked === undefined ? (
        <CheckboxPrimitive.Indicator data-slot={MARK_SLOT} className={MARK}>
          <CheckIcon />
        </CheckboxPrimitive.Indicator>
      ) : (
        props.checked && (
          <span
            data-slot={MARK_SLOT}
            className={cn("pointer-events-none", MARK)}
          >
            {props.checked === "indeterminate" ? <MinusIcon /> : <CheckIcon />}
          </span>
        )
      )}
    </CheckboxPrimitive.Root>
  )
}

export { Checkbox }
