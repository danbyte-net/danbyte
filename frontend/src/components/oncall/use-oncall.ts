import { useMemo } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useDateFormat } from "@/lib/datetime"
import { refreshIn } from "@/lib/oncall"
import type { OnCallContact, OnCallNow, OnCallTeam } from "@/lib/oncall"
import {
  pickedPerson,
  unreachable,
  useContactOptions,
} from "@/lib/use-contact-options"
import type { ComboboxOption } from "@/components/ui/combobox"
import { useMe } from "@/lib/use-me"

/** Every on-call query starts with this, so one write refreshes them all. */
const KEY = "oncall"

export function useRefreshOnCall() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: [KEY] })
}

/** Who is on call now. The badge in the top bar and the page read the same
 * answer; it is asked again every minute and at the next handover. */
export function useOnCallNow() {
  const { canDo } = useMe()
  return useQuery({
    queryKey: [KEY, "current"],
    queryFn: () => api<OnCallNow>("/api/oncall/current/"),
    enabled: canDo("oncallteam", "view"),
    refetchInterval: (query) => refreshIn(query.state.data, Date.now()),
    retry: false,
  })
}

export function useOnCallTeams() {
  return useQuery({
    queryKey: [KEY, "teams"],
    queryFn: () => apiAll<OnCallTeam>("/api/oncall/teams/"),
  })
}

export const onCallKey = (...rest: string[]) => [KEY, ...rest]

/** A moment with its day of the week: "Mon 2026-12-28 08:00". */
export function useWhen() {
  const f = useDateFormat()
  return (iso: string) =>
    `${f.formatCustom(iso, { weekday: "short" })} ${f.formatDateTime(iso)}`
}

/** The people a form offers, and the contacts it saves for them. `known` are
 * the ones it holds already: the reader may not have the right to list them. */
export function useOnCallPeople(
  known: readonly (OnCallContact | null | undefined)[]
) {
  const qc = useQueryClient()
  const picker = useContactOptions({ reach: true })
  const options = useMemo<ComboboxOption[]>(() => {
    const more = new Map<string, ComboboxOption>()
    for (const c of known)
      if (c && !picker.options.some((o) => o.value === c.id))
        more.set(c.id, {
          value: c.id,
          label: c.name,
          tab: "contacts",
          note: unreachable(c),
        })
    return [...picker.options, ...more.values()]
  }, [picker.options, known])

  /** The contact behind a picked account, when it has one already. */
  const linked = (value: string) => {
    const person = pickedPerson(value)
    if (person === null) return value
    return picker.contacts.find((c) => c.user?.id === person)?.id
  }

  /** The id to save for a picked value. An account without a contact gets
   * one, as when it is attached to an object. */
  const contactId = async (value: string): Promise<string> => {
    const known_ = linked(value)
    if (known_) return known_
    const made = await api<{ id: string }>("/api/oncall/people/", {
      method: "POST",
      body: JSON.stringify({ user_id: pickedPerson(value) }),
    })
    void qc.invalidateQueries({ queryKey: ["contacts-picker"] })
    return made.id
  }

  return {
    options,
    tabs: picker.tabs,
    optionOf: (value: string) => options.find((o) => o.value === value),
    /** Two picks that are the same person. */
    same: (a: string, b: string) =>
      a === b || (linked(a) !== undefined && linked(a) === linked(b)),
    contactId,
  }
}
