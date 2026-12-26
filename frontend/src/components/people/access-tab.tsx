import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { PersonAccess, PersonGrant, PersonPage } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { TimeCell } from "@/components/cells/time-ago"
import { PersonLogins } from "@/components/logins/person-logins"
import { KvCard, dash } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { OpenTerminals } from "@/components/open-terminals"
import { QueryError } from "@/components/query-error"
import { WriteModeBadge } from "@/components/write-mode"

const SIGN_IN = { local: "Password", ldap: "LDAP", sso: "SSO" }

/** For administrators: what this person may do here and how they sign in. */
export function PersonAccessTab({ person }: { person: PersonPage }) {
  const { me } = useMe()
  const { formatDate } = useDateFormat()
  const q = useQuery({
    queryKey: ["person-access", person.id],
    queryFn: () => api<PersonAccess>(`/api/people/${person.id}/access/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const a = q.data
  if (!a) return null
  return (
    <div className="grid gap-6">
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <KvCard
          title="Access"
          rows={[
            { label: "Reads and edits", value: inWords(a) },
            {
              label: "Groups",
              value: a.groups.map((g) => g.name).join(", ") || dash,
            },
          ]}
        />
        <KvCard
          title="Sign-in"
          rows={[
            {
              label: "Last sign-in",
              value: a.last_login ? <TimeCell iso={a.last_login} /> : dash,
            },
            { label: "Signs in with", value: SIGN_IN[a.auth_source] },
            { label: "Second factor", value: a.mfa_active ? "Yes" : "No" },
            { label: "Account made", value: formatDate(a.date_joined) },
          ]}
        />
      </div>
      {a.grants && (
        <Section title="Rights">
          <SimpleTable
            columns={GRANTS}
            data={a.grants}
            getRowKey={(g) => g.id}
            empty={a.is_superuser ? "Superuser: every right." : "No rights."}
          />
        </Section>
      )}
      <Section title="API tokens">
        <SimpleTable
          columns={TOKENS}
          data={a.tokens}
          getRowKey={(t) => t.id}
          empty="No tokens."
        />
      </Section>
      <PersonLogins person={person} />
      {me.ssh_terminal_enabled && (
        <OpenTerminals
          userId={person.id}
          heading={(title, table) => <Section title={title}>{table}</Section>}
        />
      )}
    </div>
  )
}

function Section({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <section>
      <h2 className="mb-2 text-[11px] font-semibold tracking-wide uppercase">
        {title}
      </h2>
      {children}
    </section>
  )
}

/** The Users page's reading of somebody's rights, as a sentence. */
function inWords({ summary: s, is_superuser }: PersonAccess): string {
  if (is_superuser) return "Superuser, everything in every tenant"
  if (s.is_admin) return "Administrator, everything in this tenant"
  const sites = s.editable_sites.map((x) => x.name).join(", ")
  const edits =
    s.edit_scope === "all"
      ? "edits at every site"
      : s.edit_scope === "sites"
        ? `edits at ${sites}`
        : "edits nothing"
  const reads =
    s.read_scope === "all"
      ? "Reads every site"
      : s.read_scope === "sites"
        ? "Reads their sites"
        : "Reads what the rights below say"
  return `${reads}, ${edits}`
}

const verb = (v: string) => v.replaceAll("_", " ")

function some(names: string[], max = 4): string {
  return names.length > max
    ? `${names.slice(0, max).join(", ")} and ${names.length - max} more`
    : names.join(", ")
}

const GRANTS: SimpleColumn<PersonGrant>[] = [
  {
    id: "name",
    header: "Right",
    cell: (g) => <span className="font-medium">{g.name}</span>,
  },
  {
    id: "may",
    header: "May",
    cell: (g) => {
      const text = some(g.actions.map(verb), 6)
      return text.charAt(0).toUpperCase() + text.slice(1)
    },
  },
  { id: "what", header: "What", flex: true, cell: (g) => some(g.types) },
  {
    id: "where",
    header: "Where",
    cell: (g) => (
      <span className="inline-flex items-center gap-1.5">
        {g.site_limited ? some(g.sites) || "Other tenants" : "All sites"}
        {g.constrained && <Badge variant="outline">Some rows</Badge>}
      </span>
    ),
  },
  {
    id: "through",
    header: "Through",
    cell: (g) => g.through.join(", ") || "Given directly",
  },
]
const TOKENS: SimpleColumn<PersonAccess["tokens"][number]>[] = [
  {
    id: "name",
    header: "Name",
    flex: true,
    cell: (t) => (
      <span className="inline-flex items-center gap-1.5 font-medium">
        {t.name}
        {t.is_expired && <Badge variant="secondary">Expired</Badge>}
      </span>
    ),
  },
  {
    id: "mode",
    header: "Access",
    cell: (t) => (
      <span className="inline-flex gap-1.5">
        <WriteModeBadge mode={t.mode} />
        {t.secrets_now && <Badge variant="warning">Reads secrets</Badge>}
      </span>
    ),
  },
  {
    id: "used",
    header: "Last used",
    cell: (t) => (t.last_used_at ? <TimeCell iso={t.last_used_at} /> : dash),
  },
  {
    id: "expires",
    header: "Expires",
    cell: (t) => (t.expires_at ? <TimeCell iso={t.expires_at} /> : "Never"),
  },
]
