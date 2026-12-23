import type { ClipboardEvent } from "react"

import { Field } from "@/components/forms"
import { Input } from "@/components/ui/input"

/** A password for another system. Not `type="password"`: the browser would
 * offer the Danbyte password here, and offer to save this one. */
export function SecretField({
  label,
  value,
  onChange,
  error,
  hint,
  autoFocus,
  onPaste,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  error?: string
  hint?: string
  autoFocus?: boolean
  onPaste?: (e: ClipboardEvent<HTMLInputElement>) => void
}) {
  return (
    <Field label={label} error={error} hint={hint}>
      <Input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onPaste={onPaste}
        autoFocus={autoFocus}
        autoComplete="off"
        autoCorrect="off"
        autoCapitalize="off"
        spellCheck={false}
        data-1p-ignore=""
        data-lpignore="true"
        data-bwignore="true"
        data-form-type="other"
        className="font-mono [-webkit-text-security:disc]"
      />
    </Field>
  )
}
