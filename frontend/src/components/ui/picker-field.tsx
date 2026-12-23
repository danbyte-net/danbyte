import * as React from "react"
import { flushSync } from "react-dom"
import type { LucideIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  useFieldControl,
  useFieldControlProps,
} from "@/components/ui/field-control"
import {
  Popover,
  PopoverAnchor,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { cn } from "@/lib/utils"

// What the three pickers share (ui/date-picker, ui/time-picker,
// ui/date-time-picker): a box to type in, a button, and a popover to pick
// from. The keyboard is the native field's: Up and Down step the part the
// caret is in, Alt+Down opens, Escape closes the popover and nothing else.

/** The props every picker takes. */
export interface PickerProps {
  /** "" or null for none. */
  value: string | null | undefined
  /** Called with the new value, "" when cleared. */
  onChange: (value: string) => void
  /** Earliest and latest value, written like `value`. */
  min?: string
  max?: string
  /** A value can be taken away again. Default true. */
  clearable?: boolean
  required?: boolean
  disabled?: boolean
  /** What is wrong with the value. A form with it does not submit, so it is
   * for what the page checks itself; what the server says goes on the Field. */
  error?: string
  /** Default: how to write one. */
  placeholder?: string
  /** Styles the box. */
  className?: string
  id?: string
  autoFocus?: boolean
  "aria-label"?: string
}

export interface PickerFieldProps extends Omit<
  PickerProps,
  "value" | "onChange" | "min" | "max"
> {
  /** The value as the person writes it. */
  text: string
  icon: LucideIcon
  /** The button's name, e.g. "Pick a date". */
  pick: string
  /** Text typed so far that is not a value yet; null when there is none. */
  draft: string | null
  onDraft: (text: string | null) => void
  /** Take the typed text as the value. Returns what is wrong with it. */
  commit: (text: string) => string
  /** Move the part of the value at `caret` one step up or down. */
  onStep: (caret: number, by: 1 | -1) => void
  /** A line under the box that belongs to the value: its time zone. */
  note?: string
  children: (close: () => void) => React.ReactNode
}

export function PickerField({
  text,
  icon: Icon,
  pick,
  draft,
  onDraft,
  commit,
  onStep,
  note,
  children,
  required,
  disabled,
  error: outerError,
  placeholder,
  className,
  id,
  autoFocus,
  clearable: _clearable,
  "aria-label": ariaLabel,
}: PickerFieldProps) {
  const [open, setOpen] = React.useState(false)
  const [problem, setProblem] = React.useState("")
  const box = React.useRef<HTMLDivElement>(null)
  const input = React.useRef<HTMLInputElement>(null)
  const byPointer = React.useRef(false)
  const caret = React.useRef<number | null>(null)
  const inField = useFieldControl() !== null
  const errorId = React.useId()
  const noteId = React.useId()

  // Whatever is wrong, the form around it must not go out with the last value
  // while the box says something else.
  const error = problem || outerError || ""
  React.useEffect(() => {
    input.current?.setCustomValidity(error)
  }, [error])

  // Picked, or set from outside: what was typed no longer stands.
  React.useEffect(() => {
    if (draft === null) setProblem("")
  }, [draft, text])

  React.useLayoutEffect(() => {
    if (caret.current === null) return
    input.current?.setSelectionRange(caret.current, caret.current)
    caret.current = null
  })

  const settle = (): string => {
    if (draft === null || draft === text) {
      onDraft(null)
      return ""
    }
    const wrong = commit(draft)
    setProblem(wrong)
    return wrong
  }

  const field = useFieldControlProps({
    id,
    "aria-label": ariaLabel,
    "aria-invalid": error ? true : undefined,
    "aria-describedby":
      [note && noteId, problem && errorId].filter(Boolean).join(" ") ||
      undefined,
  })

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverAnchor asChild>
          <div
            ref={box}
            data-slot="picker"
            className={cn(
              "flex h-9 w-full min-w-0 items-center rounded-md border border-input bg-transparent pr-1 pl-2.5 text-base shadow-xs transition-[color,box-shadow] focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/50 md:text-sm dark:bg-input/30",
              error &&
                "border-destructive ring-3 ring-destructive/20 dark:border-destructive/50 dark:ring-destructive/40",
              disabled && "pointer-events-none opacity-50",
              className
            )}
          >
            <input
              {...field}
              ref={input}
              type="text"
              autoComplete="off"
              spellCheck={false}
              autoFocus={autoFocus}
              required={required}
              disabled={disabled}
              placeholder={placeholder}
              value={draft ?? text}
              className="num h-full w-full min-w-0 bg-transparent text-[length:inherit] outline-none placeholder:text-muted-foreground"
              onChange={(e) => {
                setProblem("")
                onDraft(e.target.value)
              }}
              onClick={() => {
                byPointer.current = true
                setOpen(true)
              }}
              onBlur={settle}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  // The form submits next: it must see the new value.
                  let wrong = ""
                  flushSync(() => {
                    wrong = settle()
                  })
                  if (wrong) e.preventDefault()
                  else setOpen(false)
                } else if (e.key === "ArrowDown" && e.altKey) {
                  e.preventDefault()
                  settle()
                  byPointer.current = false
                  setOpen(true)
                } else if (
                  (e.key === "ArrowDown" || e.key === "ArrowUp") &&
                  !e.ctrlKey &&
                  !e.metaKey
                ) {
                  e.preventDefault()
                  const at = e.currentTarget.selectionStart ?? 0
                  if (settle()) return
                  caret.current = at
                  onStep(at, e.key === "ArrowUp" ? 1 : -1)
                } else if (e.key === "Tab") {
                  setOpen(false)
                }
              }}
            />
            <PopoverTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                disabled={disabled}
                aria-label={ariaLabel ? `${pick}: ${ariaLabel}` : pick}
                className="size-6 shrink-0 text-muted-foreground"
                onClick={() => {
                  byPointer.current = false
                }}
              >
                <Icon className="size-3.5" />
              </Button>
            </PopoverTrigger>
          </div>
        </PopoverAnchor>
        <PickerContent
          box={box}
          input={input}
          stay={byPointer}
          label={ariaLabel ?? pick}
        >
          {children(() => setOpen(false))}
        </PickerContent>
      </Popover>
      {note && !problem && (
        <p
          id={noteId}
          className="text-[10px] whitespace-normal text-amber-700 dark:text-amber-400"
        >
          {note}
        </p>
      )}
      {(problem || (outerError && !inField)) && (
        <p
          id={errorId}
          role="alert"
          className="text-[11px] whitespace-normal text-destructive"
        >
          {error}
        </p>
      )}
    </>
  )
}

function PickerContent({
  box,
  input,
  stay,
  label,
  children,
}: {
  box: React.RefObject<HTMLDivElement | null>
  input: React.RefObject<HTMLInputElement | null>
  /** Opened by a click in the box: the caret stays there. */
  stay: React.RefObject<boolean>
  label: string
  children: React.ReactNode
}) {
  return (
    <PopoverContent
      align="start"
      collisionPadding={8}
      aria-label={label}
      className="max-h-(--radix-popover-content-available-height) w-auto gap-2 overflow-y-auto p-3"
      ref={keepWheel}
      onOpenAutoFocus={(e) => {
        e.preventDefault()
        if (stay.current) return
        const content = e.target as HTMLElement
        const start =
          content.querySelector<HTMLElement>("[data-start=true]") ??
          content.querySelector<HTMLElement>("[tabindex='0'], button")
        start?.focus()
      }}
      // The box belongs to the popover: a click in it keeps it open.
      onInteractOutside={(e) => {
        if (box.current?.contains(e.target as Node)) e.preventDefault()
      }}
      onCloseAutoFocus={(e) => {
        e.preventDefault()
        const at = document.activeElement
        if (!at || at === document.body) input.current?.focus()
      }}
    >
      {children}
    </PopoverContent>
  )
}

/** An open dialog stops the wheel everywhere outside itself, and this popover
 * is drawn outside it. */
function keepWheel(el: HTMLElement | null) {
  if (!el) return
  const stop = (e: Event) => e.stopPropagation()
  el.addEventListener("wheel", stop, { passive: true })
  el.addEventListener("touchmove", stop, { passive: true })
  return () => {
    el.removeEventListener("wheel", stop)
    el.removeEventListener("touchmove", stop)
  }
}

/** The popover's bottom row: a shortcut on the left, Clear on the right. */
export function PickerFooter({
  now,
  onNow,
  nowDisabled,
  onClear,
  children,
}: {
  now?: string
  onNow?: () => void
  nowDisabled?: boolean
  /** Left out when there is nothing to clear. */
  onClear?: () => void
  children?: React.ReactNode
}) {
  if (!now && !onClear && !children) return null
  return (
    <div className="flex items-center gap-2 border-t border-border pt-2">
      {now && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 px-2 text-xs"
          disabled={nowDisabled}
          onClick={onNow}
        >
          {now}
        </Button>
      )}
      {children}
      {onClear && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="ml-auto h-7 px-2 text-xs text-muted-foreground"
          onClick={onClear}
        >
          Clear
        </Button>
      )}
    </div>
  )
}
