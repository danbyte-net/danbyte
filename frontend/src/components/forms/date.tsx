import type { FieldProps } from "./field"

import { PICKERS, pairOf } from "@/components/ui/from-to"
import type { PairProps } from "@/components/ui/from-to"
import type { TimePickerProps } from "@/components/ui/time-picker"
import type { PickerKind } from "@/lib/date-input"
import { Field } from "./field"

type FieldPart = Omit<FieldProps, "children" | "group">
type PickerPart = Pick<
  TimePickerProps,
  | "onChange"
  | "placeholder"
  | "disabled"
  | "min"
  | "max"
  | "step"
  | "clearable"
  | "autoFocus"
>

export interface FormDateProps extends FieldPart, PickerPart {
  /** "" = empty. A day `YYYY-MM-DD`, a time `HH:MM`, a moment ISO. */
  value: string
}

function form(kind: PickerKind) {
  const Picker = PICKERS[kind]
  return function FormPicker({
    value,
    onChange,
    placeholder,
    disabled,
    min,
    max,
    step,
    clearable,
    autoFocus,
    ...field
  }: FormDateProps) {
    return (
      <Field {...field}>
        <Picker
          value={value}
          onChange={onChange}
          placeholder={placeholder}
          disabled={disabled}
          min={min}
          max={max}
          step={step}
          clearable={clearable}
          autoFocus={autoFocus}
          // The forms with a day of their own say themselves that it is
          // missing; the browser's bubble would come before them.
          required={kind !== "date" && field.required}
        />
      </Field>
    )
  }
}

/** A day. */
export const FormDate = form("date")
/** A time of day. */
export const FormTime = form("time")
/** A day and a time: a moment, in the person's time zone. */
export const FormDateTime = form("datetime")

export interface FormFromToProps extends PairProps {
  fromLabel?: string
  toLabel?: string
  required?: boolean
  /** When only the end may be left open. */
  toRequired?: boolean
  fromError?: string
  toError?: string
  fromInfo?: FieldProps["info"]
  toInfo?: FieldProps["info"]
  disabled?: boolean
  step?: number
}

/** A start and an end that know each other: two fields side by side in the
 * caller's `FormRow` or grid. */
export function FormFromTo({
  fromLabel = "From",
  toLabel = "To",
  required,
  toRequired = required,
  fromError,
  toError,
  fromInfo,
  toInfo,
  disabled,
  step,
  ...pair
}: FormFromToProps) {
  const Picker = PICKERS[pair.kind]
  const { setFrom, setTo, error } = pairOf(pair)
  return (
    <>
      <Field
        label={fromLabel}
        required={required}
        error={fromError}
        info={fromInfo}
      >
        <Picker
          value={pair.from}
          onChange={setFrom}
          required={required}
          disabled={disabled}
          step={step}
        />
      </Field>
      <Field
        label={toLabel}
        required={toRequired}
        error={error || toError}
        info={toInfo}
      >
        <Picker
          value={pair.to}
          onChange={setTo}
          required={toRequired}
          disabled={disabled}
          step={step}
          error={error}
        />
      </Field>
    </>
  )
}
