import { Textarea } from "@/components/ui/textarea"
import { Field, type FieldProps } from "./field"

type Base = Omit<FieldProps, "children">

export interface FormTextareaProps extends Base {
  value: string
  onChange: (v: string) => void
  placeholder?: string
  rows?: number
  disabled?: boolean
  autoFocus?: boolean
  /** Text as a device shows it: fixed width, no wrapping, no spelling. */
  mono?: boolean
}

export function FormTextarea({
  value,
  onChange,
  placeholder,
  rows = 2,
  disabled,
  autoFocus,
  mono,
  ...field
}: FormTextareaProps) {
  return (
    <Field {...field}>
      <Textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        rows={rows}
        disabled={disabled}
        autoFocus={autoFocus}
        {...(mono && {
          wrap: "off",
          spellCheck: false,
          autoComplete: "off",
          // The box grows with its text, so its rows are the least it has.
          style: { minHeight: `${rows * 1.25 + 1}rem` },
          className:
            "max-h-96 overflow-auto font-mono text-xs leading-5 md:text-xs",
        })}
      />
    </Field>
  )
}
