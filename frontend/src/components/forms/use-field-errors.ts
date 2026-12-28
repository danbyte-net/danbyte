import { useCallback, useState } from "react"

import { ApiError, apiErrorMessage, firstErrorText } from "@/lib/api"
import { ProofCancelled } from "@/lib/prove"
import { SaveStopped } from "@/lib/edit-conflict"

/** Bring the first errored field into view once it has rendered. */
export function showFirstError() {
  requestAnimationFrame(() => {
    const el = document.querySelector<HTMLElement>("[data-field-error]")
    if (!el) return
    el.scrollIntoView({ behavior: "smooth", block: "center" })
    // The control Field marked invalid first: a plain "first button"
    // would land on the (i) inside the label.
    ;(
      el.querySelector<HTMLElement>('[aria-invalid="true"]') ??
      el.querySelector<HTMLElement>("input, textarea, button, select")
    )?.focus({
      preventScroll: true,
    })
  })
}

// Manages the per-field error map that DRF 400 responses populate.
// Pass the result of `catch(handleApiError)` into the mutation's onError.
//
//   const { fieldErrors, handleApiError, reset } = useFieldErrors()
//   const m = useMutation({ ... onError: handleApiError, onSuccess: reset })
//   <FormText label="Name" error={fieldErrors.name} ... />
export function useFieldErrors() {
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})

  const reset = useCallback(() => setFieldErrors({}), [])

  const handleApiError = useCallback((err: unknown): string | null => {
    // Not an error: a staged planned change (useSaveObject already reported it
    // and navigated away), or an edit conflict the person closed. Returning
    // null means the form shows no toast and its onSaved never runs, which is
    // exactly right - nothing was saved.
    if (err instanceof SaveStopped || err instanceof ProofCancelled) return null
    if (
      err instanceof ApiError &&
      err.status === 400 &&
      err.body &&
      typeof err.body === "object"
    ) {
      const errs: Record<string, string> = {}
      let general: string | null = null
      for (const [k, v] of Object.entries(
        err.body as Record<string, unknown>
      )) {
        // A nested list's errors (per item, keyed by index) read as their
        // first message, naming the row.
        const msg = firstErrorText(v) ?? String(v)
        // `detail` / `non_field_errors` aren't tied to a form field - surface
        // them as the toast message instead of silently highlighting nothing.
        // `payload` is a planned change's own refusal ("Nothing changed - no
        // plan was recorded."): a sentence about the whole form.
        if (k === "detail" || k === "non_field_errors" || k === "payload")
          general = msg
        else errs[k] = msg
      }
      setFieldErrors(errs)
      // A 400 on a tall two-column form can highlight a field the operator
      // isn't looking at - the save just seems to do nothing. Bring the
      // first errored field into view once it has rendered.
      if (Object.keys(errs).length > 0 && typeof document !== "undefined") {
        showFirstError()
      }
      const first = Object.entries(errs)[0]
      if (first) {
        // Name the field and the reason: the field may not be on this form
        // (or folded away), and "check the highlighted fields" then points
        // at nothing.
        return general ?? `Couldn't save - ${fieldLabel(first[0])}: ${first[1]}`
      }
      return general ?? "Couldn't save."
    }
    return apiErrorMessage(err, "Unknown error")
  }, [])

  return { fieldErrors, handleApiError, reset }
}

/** `topology_card` / `site_id` / `custom_fields.owner` -> "Topology card" /
 * "Site" / "Owner": a readable name for a server error key. */
export function fieldLabel(key: string): string {
  const last = key.split(".").pop() ?? key
  const words = last
    .replace(/_ids?$/, "")
    .replace(/_/g, " ")
    .trim()
  return words ? words[0].toUpperCase() + words.slice(1) : key
}
