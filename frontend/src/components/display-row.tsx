import { createContext, useContext, useId } from "react"
import type { ReactNode } from "react"

import { SlidersHorizontal } from "lucide-react"

import { BarMenuTrigger } from "@/components/map-toolbar"
import { InfoTip } from "@/components/ui/info-tip"
import { Kbd } from "@/components/ui/kbd"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

// The rows of a Display menu: one line each, the label on the left and its
// control on the right, every choice's control as wide as the next one's so
// they stand in one column. On/off is a Switch, one of a few a Select, a
// size a Slider.

/** Where the menu and its lists mount: the fullscreen frame, if any. */
const DisplayContainer = createContext<HTMLElement | null>(null)

/** The **Display** button of a view and the menu it opens, for the rows
 * below. */
export function DisplayPopover({
  container = null,
  align = "end",
  children,
}: {
  container?: HTMLElement | null
  align?: "start" | "end"
  children: ReactNode
}) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <BarMenuTrigger>
          <SlidersHorizontal /> Display
        </BarMenuTrigger>
      </PopoverTrigger>
      <PopoverContent
        align={align}
        collisionPadding={12}
        container={container ?? undefined}
        aria-label="Display"
        className="max-h-(--radix-popover-content-available-height) w-[21rem] gap-0 overflow-y-auto p-2"
      >
        <DisplayContainer.Provider value={container}>
          {children}
        </DisplayContainer.Provider>
      </PopoverContent>
    </Popover>
  )
}

/** The width of a control that is wider than a switch. */
export const DISPLAY_CONTROL = "w-36 shrink-0"

interface RowProps {
  label: string
  /** An explanation behind an (i). */
  info?: ReactNode
  /** The key that does the same in the view. */
  shortcut?: string
  /** Why the setting does nothing now: the row is greyed and says so when
   * pointed at or focused. */
  disabled?: string | false
}

/** One line of the menu. The control takes the `id` its label points at. */
export function DisplayRow({
  label,
  info,
  shortcut,
  disabled,
  children,
}: RowProps & {
  children: (control: { id: string; disabled: boolean }) => ReactNode
}) {
  const id = useId()
  const off = !!disabled
  const row = (
    <div
      data-slot="display-row"
      // A disabled control takes neither pointer nor focus, so the row does,
      // for its reason.
      {...(off
        ? { tabIndex: 0, role: "group", "aria-labelledby": `${id}-label` }
        : null)}
      className="flex h-8 items-center gap-2 rounded px-2 text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
    >
      <label
        id={`${id}-label`}
        htmlFor={id}
        className={cn("whitespace-nowrap", off && "opacity-50")}
      >
        {label}
      </label>
      {info && <InfoTip>{info}</InfoTip>}
      {shortcut && <Kbd>{shortcut}</Kbd>}
      <span
        className={cn(
          "ml-auto flex items-center",
          off && "pointer-events-none"
        )}
      >
        {children({ id, disabled: off })}
      </span>
    </div>
  )
  if (!disabled) return row
  return (
    <Tooltip>
      <TooltipTrigger asChild>{row}</TooltipTrigger>
      <TooltipContent side="left" variant="default">
        {disabled}
      </TooltipContent>
    </Tooltip>
  )
}

export function DisplaySwitch({
  checked,
  onChange,
  ...row
}: RowProps & { checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <DisplayRow {...row}>
      {(control) => (
        <Switch
          {...control}
          size="sm"
          checked={checked}
          onCheckedChange={onChange}
        />
      )}
    </DisplayRow>
  )
}

export interface DisplayOption<TValue extends string> {
  value: TValue
  label: string
}

/** One of a few. Several lists of options are divided by a line. */
export function DisplaySelect<TValue extends string>({
  value,
  options,
  onChange,
  ...row
}: RowProps & {
  value: TValue
  options:
    | readonly DisplayOption<TValue>[]
    | readonly (readonly DisplayOption<TValue>[])[]
  onChange: (value: TValue) => void
}) {
  const container = useContext(DisplayContainer)
  const groups = (
    Array.isArray(options[0]) ? options : [options]
  ) as readonly (readonly DisplayOption<TValue>[])[]
  return (
    <DisplayRow {...row}>
      {(control) => (
        <Select
          value={value}
          onValueChange={(v) => onChange(v as TValue)}
          disabled={control.disabled}
        >
          <SelectTrigger
            id={control.id}
            size="sm"
            className={cn(
              DISPLAY_CONTROL,
              "py-0 text-xs data-[size=sm]:h-7 [&_svg]:size-3.5!"
            )}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent container={container ?? undefined}>
            {groups.map((group, i) => (
              <SelectGroup key={group[0].value}>
                {i > 0 && <SelectSeparator />}
                {group.map((o) => (
                  <SelectItem key={o.value} value={o.value} className="text-xs">
                    {o.label}
                  </SelectItem>
                ))}
              </SelectGroup>
            ))}
          </SelectContent>
        </Select>
      )}
    </DisplayRow>
  )
}

export function DisplaySlider({
  value,
  valueText,
  min,
  max,
  step,
  onChange,
  ...row
}: RowProps & {
  value: number
  /** The value in words, beside the slider. */
  valueText: string
  min: number
  max: number
  step: number
  onChange: (value: number) => void
}) {
  return (
    <DisplayRow {...row}>
      {({ id, disabled }) => (
        <span className={cn(DISPLAY_CONTROL, "flex items-center gap-2")}>
          <Slider
            min={min}
            max={max}
            step={step}
            value={[value]}
            disabled={disabled}
            onValueChange={(v) => onChange(v[0])}
            thumbProps={{
              id,
              "aria-labelledby": `${id}-label`,
              "aria-valuetext": valueText,
            }}
          />
          <span
            className={cn(
              "w-14 shrink-0 text-right text-xs whitespace-nowrap text-muted-foreground tabular-nums",
              disabled && "opacity-50"
            )}
          >
            {valueText}
          </span>
        </span>
      )}
    </DisplayRow>
  )
}

/** A line between two groups of rows. */
export function DisplayDivider() {
  return <div role="separator" className="mx-2 my-1 h-px bg-border" />
}
