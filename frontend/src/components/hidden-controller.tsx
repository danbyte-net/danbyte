import { Field } from "@/components/forms"

/** The controller field of a station or an I/O system whose controller this
 * person may not view (#570): there is one, so it is not theirs to pick. */
export function HiddenControllerField() {
  return (
    <Field label="Controller" group info="You may not view this device.">
      <div className="flex h-9 items-center rounded-md border border-border bg-muted/40 px-3 text-sm text-muted-foreground">
        Hidden
      </div>
    </Field>
  )
}
