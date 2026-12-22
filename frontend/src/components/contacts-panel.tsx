import { useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Plus, X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { PEOPLE_ENDPOINT } from "@/lib/people"
import type { Person } from "@/lib/people"
import type {
  ContactAssignment,
  ContactAssignmentWritePayload,
  ContactMini,
  ContactPriority,
  ContactRoleOption,
  Paginated,
} from "@/lib/api"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { Combobox } from "@/components/ui/combobox"
import type { ComboboxOption } from "@/components/ui/combobox"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { QueryError } from "@/components/query-error"
import { ContactName } from "@/components/cells/contact-name"
import { UserAvatar } from "@/components/user-avatar"
import { apiErrorToast } from "@/lib/api-toast"

/** Picker values for people: their linked contact is made on attach. */
const PERSON = "user:"

const NO_PEOPLE: Person[] = []

const PICK_TABS = [
  { value: "contacts", label: "Contacts", emptyText: "No contacts." },
  { value: "people", label: "People", emptyText: "No people." },
]

const PRIORITIES: { value: ContactPriority; label: string }[] = [
  { value: "primary", label: "Primary" },
  { value: "secondary", label: "Secondary" },
  { value: "tertiary", label: "Tertiary" },
  { value: "inactive", label: "Inactive" },
]

/**
 * Per-object contacts - lists the contacts attached to one object (by the
 * `object_type` label + `object_id` convention) and lets the user attach a
 * contact in a role at a priority, or detach one. Drop into any detail page.
 *
 * The picker's People tab attaches a Danbyte account: the server makes or
 * reuses that person's linked contact in the same request. The tab shows
 * only when the caller may list people (`/api/people/`).
 */
export function ContactsPanel({
  objectType,
  objectId,
}: {
  objectType: string
  objectId: string
}) {
  const qc = useQueryClient()
  const key = ["contact-assignments", objectType, objectId]
  const [contactId, setContactId] = useState<string | null>(null)
  const [roleId, setRoleId] = useState<string | null>(null)
  const [priority, setPriority] = useState<ContactPriority>("primary")

  const q = useQuery({
    queryKey: key,
    queryFn: () =>
      api<Paginated<ContactAssignment>>(
        `/api/contact-assignments/?object_type=${objectType}&object_id=${objectId}&page_size=500`
      ),
  })
  const contacts = useQuery({
    queryKey: ["contacts-picker"],
    queryFn: () => apiAll<ContactMini>("/api/contacts/?picker=1"),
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
  const roles = useQuery({
    queryKey: ["contact-roles-picker"],
    queryFn: () => apiAll<ContactRoleOption>("/api/contact-roles/?picker=1"),
    staleTime: 10 * 60_000,
  })

  const withPeople = people.isSuccess
  const peopleRows = people.isSuccess ? people.data.results : NO_PEOPLE
  const contactOptions = useMemo<ComboboxOption[]>(
    () => [
      ...(contacts.data?.results ?? []).map((c) => ({
        value: c.id,
        label: c.title ? `${c.name} · ${c.title}` : c.name,
        tab: "contacts",
        leading: c.user ? (
          <UserAvatar
            name={c.name}
            avatar={c.user.avatar}
            id={c.user.id}
            size="sm"
          />
        ) : undefined,
      })),
      ...peopleRows.map((p) => {
        const name = p.display_name || p.username
        return {
          value: `${PERSON}${p.id}`,
          label: name,
          tab: "people",
          hint: name !== p.username ? p.username : undefined,
          leading: (
            <UserAvatar name={name} avatar={p.avatar} id={p.id} size="sm" />
          ),
        }
      }),
    ],
    [contacts.data, peopleRows]
  )

  const refresh = () => qc.invalidateQueries({ queryKey: key })

  const add = useMutation({
    mutationFn: () => {
      const target: ContactAssignmentWritePayload = contactId?.startsWith(
        PERSON
      )
        ? {
            user_id: Number(contactId.slice(PERSON.length)),
            role_id: roleId,
            object_type: objectType,
            object_id: objectId,
            priority,
          }
        : {
            contact_id: contactId ?? undefined,
            role_id: roleId,
            object_type: objectType,
            object_id: objectId,
            priority,
          }
      return api(`/api/contact-assignments/`, {
        method: "POST",
        body: JSON.stringify(target),
      })
    },
    onSuccess: () => {
      toast.success("Contact attached")
      if (contactId?.startsWith(PERSON)) {
        // A person's contact may have just been made.
        qc.invalidateQueries({ queryKey: ["contacts-picker"] })
        qc.invalidateQueries({ queryKey: ["contacts"] })
      }
      setContactId(null)
      setRoleId(null)
      setPriority("primary")
      refresh()
    },
    onError: (err) => apiErrorToast(err),
  })

  const remove = useMutation({
    mutationFn: (aid: string) =>
      api<void>(`/api/contact-assignments/${aid}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Contact detached")
      refresh()
    },
    onError: (err) => apiErrorToast(err),
  })

  const rows = q.data?.results ?? []

  const columns: SimpleColumn<ContactAssignment>[] = [
    {
      id: "contact",
      header: "Contact",
      cell: (a) => <ContactName contact={a.contact} />,
    },
    {
      id: "email",
      header: "Email",
      flex: true,
      cell: (a) =>
        a.contact.email ? (
          <a
            href={`mailto:${a.contact.email}`}
            className="font-mono text-xs text-muted-foreground hover:text-primary"
          >
            {a.contact.email}
          </a>
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "role",
      header: "Role",
      cell: (a) =>
        a.role ? (
          <span className="text-xs">{a.role.name}</span>
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "priority",
      header: "Priority",
      cell: (a) => (
        <span className="text-xs capitalize">{a.priority_display}</span>
      ),
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (a) => (
        <button
          type="button"
          onClick={() => remove.mutate(a.id)}
          disabled={remove.isPending}
          className="inline-flex h-6 w-6 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-destructive"
          aria-label="Detach contact"
          title="Detach contact"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      ),
    },
  ]

  return (
    <Section title="Contacts" count={rows.length}>
      <div className="max-w-3xl space-y-3">
        {q.isError && <QueryError error={q.error} />}
        <SimpleTable
          columns={columns}
          data={rows}
          getRowKey={(a) => a.id}
          empty="No contacts attached."
        />

        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-50 flex-1">
            <Combobox
              aria-label="Contact"
              value={contactId}
              onChange={setContactId}
              options={contactOptions}
              tabs={withPeople ? PICK_TABS : undefined}
              placeholder="Attach a contact…"
              searchPlaceholder={withPeople ? "Search…" : "Search contacts…"}
            />
          </div>
          <div className="w-36">
            <Combobox
              aria-label="Role"
              value={roleId}
              onChange={setRoleId}
              options={(roles.data?.results ?? []).map((r) => ({
                value: r.id,
                label: r.name,
              }))}
              noneLabel="No role"
              placeholder="Role"
              searchPlaceholder="Search roles…"
              emptyText="No roles."
            />
          </div>
          <Select
            value={priority}
            onValueChange={(v) => setPriority(v as ContactPriority)}
          >
            <SelectTrigger aria-label="Priority" className="h-9 w-32">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PRIORITIES.map((p) => (
                <SelectItem key={p.value} value={p.value}>
                  {p.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <OutsideSet what="Contacts on an object">
            {(blocked) => (
              <Button
                type="button"
                size="sm"
                disabled={blocked || !contactId || add.isPending}
                onClick={() => add.mutate()}
              >
                <Plus className="h-3.5 w-3.5" /> Attach
              </Button>
            )}
          </OutsideSet>
        </div>
      </div>
    </Section>
  )
}
