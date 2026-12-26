import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useState } from "react"

import { api } from "@/lib/api"
import type { IPSecProfile } from "@/lib/api"
import { useUrlTab } from "@/lib/use-url-tab"
import { useMe } from "@/lib/use-me"
import { TimeCell } from "@/components/cells/time-ago"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { QueryError } from "@/components/query-error"
import { QuantumSafetyValueRow } from "@/components/cells/quantum-safety-cell"
import { Badge } from "@/components/ui/badge"
import { RevealPskButton } from "@/components/reveal-psk-button"
import { IPSecProfileDeleteDialog } from "@/components/ipsec-profile-delete-dialog"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { EmbeddedTunnelTable } from "@/components/embedded-tables"

export const Route = createFileRoute("/ipsec-profiles/$id")({
  component: IPSecProfileDetail,
})

function IPSecProfileDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["ipsec-profile", id],
    queryFn: () => api<IPSecProfile>(`/api/ipsec-profiles/${id}/`),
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
  return <Body profile={q.data} />
}

function Body({ profile: p }: { profile: IPSecProfile }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "tunnels" | "journal" | "history"
  >("overview")
  const nav = useNavigate()
  const { canDo } = useMe()
  const [deleting, setDeleting] = useState<IPSecProfile | null>(null)
  const goBack = useCallback(() => nav({ to: "/ipsec-profiles" }), [nav])

  return (
    <DetailShell
      backTo="/ipsec-profiles"
      backLabel="IPSec profiles"
      title={p.name}
      presence={{ type: "ipsecprofile", id: p.id }}
      edit={
        canDo("ipsecprofile", "change") && (
          <EditButton to="/ipsec-profiles/$id/edit" params={{ id: p.id }} />
        )
      }
      remove={
        canDo("ipsecprofile", "delete") && (
          <DeleteButton onClick={() => setDeleting(p)} />
        )
      }
      hero={
        <DetailHero
          title={p.name}
          subtitle={
            <span className="font-mono">
              {p.ike_version_display} · {p.encryption_display} ·{" "}
              {p.authentication_display}
            </span>
          }
          description={p.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "tunnels", label: "Tunnels", count: p.tunnel_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <IPSecProfileOverview profile={p} />
      </DetailTab>
      <DetailTab value="tunnels">
        <EmbeddedTunnelTable
          filter={{ ipsec_profile: p.id }}
          omitProfile
          emptyText="No tunnels use this profile yet."
        />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.ipsecprofile" objectId={p.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.ipsecprofile" objectId={p.id} />
      </DetailTab>

      <IPSecProfileDeleteDialog
        item={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

/** "Stored" plus a reveal button, or a plain "Not set". The key itself is
 * never in the page payload - revealing is a separate, audited request that
 * needs the `reveal` grant on IPsec profiles (#168). */
function KeyRow({
  profile,
  field,
  label,
}: {
  profile: IPSecProfile
  field: "psk" | "ppk"
  label: string
}) {
  const { canDo } = useMe()
  if (!profile[`${field}_set`])
    return <span className="text-muted-foreground">Not set</span>
  return (
    <span className="flex items-center gap-1.5">
      <span className="font-mono text-[13px]">••••••••</span>
      {canDo("ipsecprofile", "reveal") && (
        <RevealPskButton
          id={profile.id}
          endpoint="/api/ipsec-profiles"
          field={field}
          label={label}
        />
      )}
    </span>
  )
}

/** A group by number and name; one the list calls weak says so. */
function GroupValue({
  label,
  judgement,
}: {
  label: string
  judgement: IPSecProfile["dh_group_judgement"]
}) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="num">{label}</span>
      {judgement === "weak" && <Badge variant="warning">Weak</Badge>}
      {judgement === "" && <Badge variant="outline">Not a known group</Badge>}
    </span>
  )
}

/** An IPsec setting; empty means the IKE one applies. */
function IpsecValue({ value }: { value: string }) {
  return value ? (
    <span className="font-mono text-[13px]">{value}</span>
  ) : (
    <span className="text-muted-foreground">Same as IKE</span>
  )
}

/** The crypto parameters, which are the whole point of the object - read them
 * here before you change a profile that tunnels already depend on. */
function IPSecProfileOverview({ profile: p }: { profile: IPSecProfile }) {
  const { humanIds } = useMe()

  const details: KvRow[] = [
    ...(humanIds && p.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{p.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    { label: "Name", value: p.name, copy: p.name },
    { label: "Description", value: p.description || dash },
    { label: "Tunnels", value: <span className="num">{p.tunnel_count}</span> },
  ]

  const crypto: KvRow[] = [
    { label: "IKE version", value: p.ike_version_display },
    {
      label: "Encryption",
      value: (
        <span className="font-mono text-[13px]">{p.encryption_display}</span>
      ),
    },
    {
      label: "Authentication",
      value: (
        <span className="font-mono text-[13px]">
          {p.authentication_display}
        </span>
      ),
    },
    {
      label: "DH group",
      value: (
        <GroupValue
          label={p.dh_group_display}
          judgement={p.dh_group_judgement}
        />
      ),
    },
    {
      label: "PFS group",
      value:
        p.pfs_group != null ? (
          <GroupValue
            label={p.pfs_group_display}
            judgement={p.pfs_group_judgement}
          />
        ) : (
          dash
        ),
    },
    {
      label: "SA lifetime",
      value:
        p.sa_lifetime != null ? (
          <span className="num">{p.sa_lifetime.toLocaleString()} s</span>
        ) : (
          dash
        ),
    },
    {
      label: "Pre-shared key",
      value: <KeyRow profile={p} field="psk" label="Pre-shared key" />,
    },
  ]

  const ipsec: KvRow[] = [
    {
      label: "Encryption",
      value: <IpsecValue value={p.ipsec_encryption_display} />,
    },
    {
      label: "Authentication",
      value: <IpsecValue value={p.ipsec_authentication_display} />,
    },
    {
      label: "SA lifetime",
      value: (
        <IpsecValue
          value={
            p.ipsec_lifetime != null
              ? `${p.ipsec_lifetime.toLocaleString()} s`
              : ""
          }
        />
      ),
    },
  ]

  const off = <span className="text-muted-foreground">Off</span>
  const postQuantum: KvRow[] = [
    {
      label: "Key exchange",
      value: <QuantumSafetyValueRow value={p.quantum_safety} />,
    },
    {
      label: "Additional exchange",
      value: p.additional_key_exchanges.length
        ? `${p.additional_key_exchanges_display.join(", then ")} · ${p.kem_policy_display}`
        : off,
    },
    {
      label: "PPK",
      value: p.ppk_policy ? p.ppk_policy_display : off,
    },
    ...(p.ppk_policy
      ? [
          { label: "PPK ID", value: p.ppk_id || dash },
          {
            label: "Key",
            value: (
              <KeyRow
                profile={p}
                field="ppk"
                label="Post-quantum pre-shared key"
              />
            ),
          },
        ]
      : []),
  ]

  const record: KvRow[] = [
    { label: "Created", value: <TimeCell iso={p.created_at} /> },
    { label: "Updated", value: <TimeCell iso={p.updated_at} /> },
  ]

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <KvCard title="Profile" rows={details} />
      <KvCard title="Crypto" rows={crypto} />
      <KvCard title="Post-quantum" rows={postQuantum} />
      <KvCard title="IPsec" rows={ipsec} />
      <KvCard title="Record" rows={record} />
    </div>
  )
}
