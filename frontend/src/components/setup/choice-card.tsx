import { useRef } from "react"
import { Check } from "lucide-react"
import type { LucideIcon } from "lucide-react"

import { cn } from "@/lib/utils"

export interface Choice<T extends string> {
  value: T
  label: string
  line?: string
  icon: LucideIcon
  /** A drawing of the choice, above its name. */
  picture?: React.ReactNode
}

function Card({
  choice,
  selected,
  role,
  tabIndex,
  onSelect,
  onKeyDown,
  buttonRef,
}: {
  choice: Choice<string>
  selected: boolean
  role: "radio" | "checkbox"
  tabIndex?: number
  onSelect: () => void
  onKeyDown?: (e: React.KeyboardEvent<HTMLButtonElement>) => void
  buttonRef?: (el: HTMLButtonElement | null) => void
}) {
  const Icon = choice.icon
  return (
    <button
      ref={buttonRef}
      type="button"
      role={role}
      aria-checked={selected}
      tabIndex={tabIndex}
      onClick={onSelect}
      onKeyDown={onKeyDown}
      className={cn(
        "group relative flex min-w-0 flex-wrap items-start gap-3 rounded-lg border bg-card p-3 text-left transition-colors outline-none",
        "hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
        selected ? "border-primary bg-primary/5" : "border-border"
      )}
    >
      {choice.picture && <span className="w-full">{choice.picture}</span>}
      <span
        className={cn(
          "flex size-8 shrink-0 items-center justify-center rounded-md border",
          selected
            ? "border-primary/40 text-primary"
            : "border-border text-muted-foreground"
        )}
      >
        <Icon className="size-4" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium whitespace-nowrap">
          {choice.label}
        </span>
        {choice.line && (
          <span className="mt-0.5 block text-xs text-muted-foreground">
            {choice.line}
          </span>
        )}
      </span>
      <span
        aria-hidden
        className={cn(
          "flex size-4 shrink-0 items-center justify-center rounded-md border",
          selected
            ? "border-primary bg-primary text-primary-foreground"
            : "border-border"
        )}
      >
        {selected && <Check className="size-3" />}
      </span>
    </button>
  )
}

/** One of several cards: a radio group, arrow keys move and select. */
export function ChoiceCards<T extends string>({
  label,
  choices,
  value,
  onChange,
  className,
}: {
  label: string
  choices: Choice<T>[]
  value: T
  onChange: (v: T) => void
  className?: string
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const at = Math.max(
    0,
    choices.findIndex((c) => c.value === value)
  )
  const move = (e: React.KeyboardEvent, i: number) => {
    const delta =
      e.key === "ArrowDown" || e.key === "ArrowRight"
        ? 1
        : e.key === "ArrowUp" || e.key === "ArrowLeft"
          ? -1
          : 0
    if (!delta) return
    e.preventDefault()
    const n = (i + delta + choices.length) % choices.length
    onChange(choices[n].value)
    refs.current[n]?.focus()
  }
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={cn("grid gap-2 sm:grid-cols-2", className)}
    >
      {choices.map((c, i) => (
        <Card
          key={c.value}
          choice={c}
          role="radio"
          selected={c.value === value}
          tabIndex={i === at ? 0 : -1}
          onSelect={() => onChange(c.value)}
          onKeyDown={(e) => move(e, i)}
          buttonRef={(el) => {
            refs.current[i] = el
          }}
        />
      ))}
    </div>
  )
}

/** Any number of cards: each a checkbox, Space or Enter toggles. */
export function MultiChoiceCards<T extends string>({
  label,
  choices,
  value,
  onChange,
  className,
}: {
  label: string
  choices: Choice<T>[]
  value: T[]
  onChange: (v: T[]) => void
  className?: string
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className={cn("grid gap-2 sm:grid-cols-2", className)}
    >
      {choices.map((c) => {
        const on = value.includes(c.value)
        return (
          <Card
            key={c.value}
            choice={c}
            role="checkbox"
            selected={on}
            onSelect={() =>
              onChange(
                on ? value.filter((v) => v !== c.value) : [...value, c.value]
              )
            }
          />
        )
      })}
    </div>
  )
}
