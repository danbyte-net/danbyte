import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { CustomFieldValues } from "@/components/custom-field-display"
import { useUrlTab } from "@/lib/use-url-tab"
import { useQuery } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import {
  api,
  type Contact,
  type ContactAssignment,
  type Paginated,
} from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { TagList } from "@/components/cells/tag-list"
import { DataTable } from "@/components/data-table"
import { buildContactAssignmentColumns } from "@/components/columns/contact-assignment-columns"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { KvCard, dash, type KvRow } from "@/components/kv-card"
import { BusinessHoursSummary } from "@/components/business-hours-field"
import { PhoneLink } from "@/components/cells/phone-link"
import { QueryError } from "@/components/query-error"
import { ContactDeleteDialog } from "@/components/contact-delete-dialog"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { ObjectDocuments } from "@/components/object-documents"
import { useMe } from "@/lib/use-me"
import { PersonLink, UserAvatar } from "@/components/user-avatar"

export const Route = createFileRoute("/contacts/$id")({
  component: ContactDetail,
})

function ContactDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["contact", id],
    queryFn: () => api<Contact>(`/api/contacts/${id}/`),
  })
  if (q.isLoading)
    return <p className="p-6 text-sm text-muted-foreground">Loading…</p>
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body contact={q.data} />
}

function Body({ contact: c }: { contact: Contact }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "assignments" | "documents" | "journal" | "history"
  >("overview")
  const nav = useNavigate()
  const { canDo, humanIds } = useMe()
  const [deleting, setDeleting] = useState<Contact | null>(null)
  const goBack = useCallback(() => nav({ to: "/contacts" }), [nav])

  const contactRows: KvRow[] = [
    ...(humanIds && c.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{c.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Email",
      value: c.email ? (
        <a href={`mailto:${c.email}`} className="link font-mono">
          {c.email}
        </a>
      ) : (
        dash
      ),
    },
    { label: "Phone", value: c.phone ? <PhoneLink phone={c.phone} /> : dash },
    {
      label: "Link",
      value: c.link ? (
        <a href={c.link} target="_blank" rel="noreferrer" className="link">
          {c.link}
        </a>
      ) : (
        dash
      ),
    },
    {
      label: "Address",
      value: c.address ? (
        <span className="whitespace-pre-line">{c.address}</span>
      ) : (
        dash
      ),
      copy: c.address || undefined,
    },
    {
      label: "Working hours",
      value: (
        <BusinessHoursSummary
          display={c.business_hours_display}
          openNow={c.open_now}
        />
      ),
    },
    {
      label: "Comments",
      value: c.comments ? (
        <span className="whitespace-pre-line">{c.comments}</span>
      ) : (
        dash
      ),
    },
  ]

  return (
    <DetailShell
      backTo="/contacts"
      backLabel="Contacts"
      title={c.name}
      presence={{ type: "contact", id: c.id }}
      edit={
        canDo("contact", "change") && (
          <EditButton to="/contacts/$id/edit" params={{ id: c.id }} />
        )
      }
      remove={
        canDo("contact", "delete") && (
          <DeleteButton onClick={() => setDeleting(c)} />
        )
      }
      hero={
        <DetailHero
          title={
            c.user ? (
              <span className="flex items-center gap-2.5">
                <UserAvatar
                  name={c.name}
                  avatar={c.user.avatar}
                  id={c.user.id}
                  size="lg"
                />
                {c.name}
              </span>
            ) : (
              c.name
            )
          }
          badges={
            <>
              {c.user && (
                <PersonLink
                  name={c.name}
                  avatar={c.user.avatar}
                  id={c.user.id}
                  className="inline-flex"
                >
                  <Badge variant="secondary">User</Badge>
                </PersonLink>
              )}
              {c.title && (
                <span className="text-sm text-muted-foreground">{c.title}</span>
              )}
              {/* The group now has a page of its own - the badge is the way
                  back up to "who else is in this team". */}
              {c.group && (
                <Link to="/contact-groups/$id" params={{ id: c.group.id }}>
                  <Badge variant="secondary" className="link">
                    {c.group.name}
                  </Badge>
                </Link>
              )}
            </>
          }
          tags={
            c.tags.length > 0 && <TagList tags={c.tags} listTo="/contacts" />
          }
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        {
          value: "assignments",
          label: "Attached to",
          count: c.assignment_count,
        },
        { value: "documents", label: "Documents", count: c.document_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <div className="grid gap-6 lg:grid-cols-2">
          <KvCard title="Contact" rows={contactRows} />
          <CustomFieldValues
            model="contact"
            values={c.custom_fields}
            layout="cards"
          />
        </div>
      </DetailTab>
      <DetailTab value="assignments">
        <ContactAssignmentsTable contactId={c.id} />
      </DetailTab>
      <DetailTab value="documents">
        <ObjectDocuments objectType="api.contact" objectId={c.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.contact" objectId={c.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.contact" objectId={c.id} />
      </DetailTab>

      <ContactDeleteDialog
        contact={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

function ContactAssignmentsTable({ contactId }: { contactId: string }) {
  const q = useQuery({
    queryKey: ["contact-assignments", "by-contact", contactId],
    queryFn: () =>
      api<Paginated<ContactAssignment>>(
        `/api/contact-assignments/?contact=${contactId}&page_size=500`
      ),
  })
  // This page *is* the contact, so the "contact" column would repeat the title.
  const columns = useMemo<ColumnDef<ContactAssignment, unknown>[]>(
    () => buildContactAssignmentColumns({ omit: ["contact", "updated"] }),
    []
  )

  if (q.isLoading)
    return <p className="text-sm text-muted-foreground">Loading…</p>
  if (q.isError) return <QueryError error={q.error} />
  const rows = q.data?.results ?? []
  if (rows.length === 0)
    return (
      <p className="text-sm text-muted-foreground">
        This contact isn't attached to anything yet.
      </p>
    )
  return <DataTable data={rows} columns={columns} flexColumn="type" embedded />
}
