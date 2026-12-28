import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"

import { apiAll } from "@/lib/api-all"
import { PEOPLE_ENDPOINT } from "@/lib/people"
import type { Person } from "@/lib/people"
import type { ContactMini } from "@/lib/api"
import type { ComboboxOption } from "@/components/ui/combobox"
import { UserAvatar } from "@/components/user-avatar"

// The contact picker's rows: the tenant's contacts, and on a People tab its
// Danbyte accounts, for the forms that take either.

/** Picker values for people: their linked contact is made on save. */
const PERSON = "user:"

const NO_CONTACTS: ContactPick[] = []
const NO_PEOPLE: Person[] = []

const TABS = [
  { value: "contacts", label: "Contacts", emptyText: "No contacts." },
  { value: "people", label: "Danbyte accounts", emptyText: "No accounts." },
]

/** `account_off`: the contact's account is turned off. */
export type ContactPick = ContactMini & { account_off?: boolean }

/** The account a picked value stands for; null for a contact. */
export function pickedPerson(value: string | null | undefined): number | null {
  return value?.startsWith(PERSON) ? Number(value.slice(PERSON.length)) : null
}

/** Why somebody can't be reached, for the pickers that need them to be. */
export function unreachable(c: {
  email?: string | null
  account_off?: boolean
}): string | undefined {
  if (c.account_off) return "Account turned off"
  return c.email ? undefined : "No email"
}

/** `reach`: for people who are called. Marks who can't be reached, with the
 * reason, and gives everybody an avatar, also without an account. */
export function useContactOptions({ reach = false }: { reach?: boolean } = {}) {
  const contacts = useQuery({
    queryKey: ["contacts-picker"],
    queryFn: () => apiAll<ContactPick>("/api/contacts/?picker=1"),
    staleTime: 5 * 60_000,
  })
  // Members of this tenant only: a pick must belong to it. A 403 means the
  // caller may not list people - the tab is left out, not an error.
  const people = useQuery({
    queryKey: ["people-picker", "members"],
    queryFn: () => apiAll<Person>(`${PEOPLE_ENDPOINT}?members=1`),
    staleTime: 5 * 60_000,
    retry: false,
  })
  const rows = contacts.data?.results ?? NO_CONTACTS
  const persons = people.isSuccess ? people.data.results : NO_PEOPLE
  const options = useMemo<ComboboxOption[]>(
    () => [
      // Somebody the reader may not see has no id to pick by.
      ...rows
        .filter((c) => !c.hidden)
        .map((c) => ({
          value: c.id,
          label: c.title ? `${c.name} · ${c.title}` : c.name,
          tab: "contacts",
          note: reach ? unreachable(c) : undefined,
          leading: c.user ? (
            <UserAvatar
              name={c.name}
              avatar={c.user.avatar}
              id={c.user.id}
              size="sm"
            />
          ) : reach ? (
            <UserAvatar name={c.name} id={c.id} size="sm" />
          ) : undefined,
        })),
      ...persons.map((p) => {
        const name = p.display_name || p.username
        return {
          value: `${PERSON}${p.id}`,
          label: name,
          tab: "people",
          hint: name !== p.username ? p.username : undefined,
          note: reach && !p.has_email ? "No email" : undefined,
          leading: (
            <UserAvatar name={name} avatar={p.avatar} id={p.id} size="sm" />
          ),
        }
      }),
    ],
    [rows, persons, reach]
  )
  return {
    options,
    /** Undefined when the reader may not list people. */
    tabs: people.isSuccess ? TABS : undefined,
    contacts: rows,
  }
}
