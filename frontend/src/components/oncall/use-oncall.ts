import { createElement, useEffect, useMemo, useState } from "react"
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { addDays, useDateFormat } from "@/lib/datetime"
import { refreshIn } from "@/lib/oncall"
import type {
  OnCallContact,
  OnCallNow,
  OnCallSchedule,
  OnCallTeam,
  OnCallWork,
} from "@/lib/oncall"
import {
  pickedPerson,
  unreachable,
  useContactOptions,
} from "@/lib/use-contact-options"
import type { ComboboxOption } from "@/components/ui/combobox"
import { UserAvatar } from "@/components/user-avatar"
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

/** What the reader finds on the tab Work, and how much. `team`: an id, "all",
 * or empty for the teams they are in. */
export function useOnCallWork(team = "") {
  return useQuery({
    queryKey: onCallKey("work", team),
    queryFn: () =>
      api<OnCallWork>(`/api/oncall/work/${team ? `?team=${team}` : ""}`),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
    retry: false,
  })
}

/** Days read around the ones drawn, so that a turn which runs on has its real
 * start and end. With a month's six weeks it stays under the 100 the server
 * gives at once. */
const AROUND = 28

/** Who has which turn on the days `first` to `last`. */
export function useOnCallSchedule(
  first: string,
  last: string,
  { team = "", enabled = true }: { team?: string; enabled?: boolean } = {}
) {
  const from = addDays(first, -AROUND)
  const to = addDays(last, AROUND)
  return useQuery({
    queryKey: onCallKey("schedule", from, to, team),
    queryFn: () =>
      api<OnCallSchedule>(
        `/api/oncall/schedule/?from=${from}&to=${to}${team ? `&team=${team}` : ""}`
      ),
    enabled,
    placeholderData: keepPreviousData,
  })
}

/** The time, moving on each minute. */
export function useMinute(): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 60_000)
    return () => window.clearInterval(t)
  }, [])
  return now
}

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
          leading: createElement(UserAvatar, {
            name: c.name,
            avatar: c.avatar,
            id: c.id,
            size: "sm",
          }),
        })
    return [...picker.options, ...more.values()]
  }, [picker.options, known])

  /** The contact behind a picked account, when it has one already. */
  const linked = (value: string) => {
    const person = pickedPerson(value)
    if (person === null) return value
    return picker.contacts.find((c) => c.user?.id === person)?.id
  }

  /** What the picker has for an account: its contact, else the person. */
  const ownValue = (userId: number) =>
    picker.contacts.find((c) => c.user?.id === userId && !c.hidden)?.id ??
    options.find((o) => pickedPerson(o.value) === userId)?.value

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
    ownValue,
  }
}
