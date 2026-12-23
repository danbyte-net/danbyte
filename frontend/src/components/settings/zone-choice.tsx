import { FormCombobox, FormSelect } from "@/components/forms"
import { useTimezoneOptions } from "@/lib/use-timezones"
import { browserZone } from "@/lib/zones"

export interface ZoneValue {
  one_timezone: boolean
  display_timezone: string
}

/** Whose time zone people see, on the install's and the tenant's Date & time
 * card. */
export function ZoneChoice({
  value,
  onChange,
}: {
  value: ZoneValue
  onChange: (patch: Partial<ZoneValue>) => void
}) {
  const options = useTimezoneOptions()
  const one = value.one_timezone
  return (
    <>
      <FormSelect
        label="Display time zone"
        value={one ? "one" : "own"}
        onChange={(v) =>
          onChange(
            v === "one"
              ? {
                  one_timezone: true,
                  // Something to start from: where the one choosing is.
                  display_timezone: value.display_timezone || browserZone(),
                }
              : { one_timezone: false }
          )
        }
        options={[
          { value: "own", label: "Each person's own" },
          { value: "one", label: "One zone for everybody" },
        ]}
        info="Each person's own is the zone of their computer. Somebody who picked a zone under Preferences keeps it either way."
      />
      <FormCombobox
        label={one ? "Time zone" : "Time zone for reports"}
        info={
          one
            ? "Pages, mails and reports all use it. Times say whose they are to anybody whose computer is in another zone."
            : "For what no one person reads: scheduled reports, digests and mails to a channel. Also for somebody who never opened Danbyte in a browser."
        }
        value={value.display_timezone || null}
        onChange={(v) => onChange({ display_timezone: v ?? "" })}
        noneLabel="UTC"
        placeholder="UTC"
        searchPlaceholder="Search time zones…"
        options={options}
      />
    </>
  )
}
