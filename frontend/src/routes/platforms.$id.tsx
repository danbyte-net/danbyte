import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useUrlTab } from "@/lib/use-url-tab"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useState } from "react"

import { api, type Platform } from "@/lib/api"
import { QueryError } from "@/components/query-error"
import { PlatformDeleteDialog } from "@/components/platform-delete-dialog"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { PlatformFindings } from "@/components/discovery/platform-findings"
import { PlatformSoftwareTab } from "@/components/platform-software-tab"
import { KvCard } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { EmbeddedDeviceTable } from "@/components/embedded-device-table"
import { EmbeddedVmTable } from "@/components/embedded-tables"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { LifecycleBadge } from "@/components/cells/lifecycle-cell"
import { LifecycleCard } from "@/components/lifecycle-card"
import { EolCard } from "@/components/eol-card"
import { EolBadge } from "@/components/cells/eol-cell"
import { Loading } from "@/components/loading"
import { dash } from "@/components/cells/dash"
import { useMe } from "@/lib/use-me"
import {
  LocalCopyButton,
  ScopeBadges,
  useCatalogScope,
} from "@/components/local-catalog"
import { VulnerabilityMappingCard } from "@/components/vulnerabilities/mapping-card"
import {
  VulnerabilitiesTab,
  useOpenMatchCount,
} from "@/components/vulnerabilities/vulnerabilities-tab"
import { useVulnSettings } from "@/components/vulnerabilities/use-vuln-settings"

export const Route = createFileRoute("/platforms/$id")({
  component: PlatformDetail,
})

function PlatformDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["platform", id],
    queryFn: () => api<Platform>(`/api/platforms/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body platform={q.data} />
}

function Body({ platform: p }: { platform: Platform }) {
  const [tab, setTab] = useUrlTab<
    | "overview"
    | "software"
    | "devices"
    | "vms"
    | "vulnerabilities"
    | "journal"
    | "history"
  >("overview")
  const nav = useNavigate()
  const [deleting, setDeleting] = useState<Platform | null>(null)
  const goBack = useCallback(() => nav({ to: "/platforms" }), [nav])
  const { humanIds } = useMe()
  const scope = useCatalogScope(p, "platform")
  const vuln = useVulnSettings()
  const openMatches = useOpenMatchCount("platform", p.id, vuln.enabled)

  const rows: KvRow[] = [
    ...(humanIds && p.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{p.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    { label: "Devices", value: <span className="num">{p.device_count}</span> },
    {
      label: "Virtual machines",
      value: <span className="num">{p.vm_count}</span>,
    },
    {
      label: "Target version",
      value: p.target_version ? (
        <span className="font-mono">{p.target_version}</span>
      ) : (
        dash
      ),
    },
    {
      label: "Version pattern",
      value: p.version_pattern ? (
        <span className="font-mono break-all">{p.version_pattern}</span>
      ) : (
        dash
      ),
    },
    {
      label: "License",
      value: p.license ? <span className="font-mono">{p.license}</span> : dash,
    },
    {
      label: "Package URL",
      value: p.purl_template ? (
        <span className="font-mono break-all">{p.purl_template}</span>
      ) : (
        dash
      ),
    },
    {
      label: "CPE",
      value: p.cpe_template ? (
        <span className="font-mono break-all">{p.cpe_template}</span>
      ) : (
        dash
      ),
    },
  ]

  return (
    <DetailShell
      backTo="/platforms"
      backLabel="Platforms"
      title={p.name}
      presence={{ type: "platform", id: p.id }}
      edit={
        scope.canChange && (
          <EditButton to="/platforms/$id/edit" params={{ id: p.id }} />
        )
      }
      actions={
        // A global platform a site editor can't change: their site's copy.
        scope.canCopy && (
          <LocalCopyButton
            endpoint="/api/platforms/"
            entry={p}
            detailTo="/platforms/$id"
            invalidate={[["platforms"], ["platforms-picker"]]}
          />
        )
      }
      remove={
        scope.canRemove && <DeleteButton onClick={() => setDeleting(p)} />
      }
      hero={
        <DetailHero
          title={p.name}
          badges={
            <>
              <LifecycleBadge state={p.lifecycle_state} />
              {p.eol && p.eol.status !== "unknown" && <EolBadge info={p.eol} />}
              <ScopeBadges
                row={p}
                slug="platform"
                promoteUrl={`/api/platforms/${p.id}/promote/`}
                invalidate={[["platforms"], ["platform", p.id]]}
                copy={{ detailTo: "/platforms/$id" }}
              />
            </>
          }
          subtitle={
            p.manufacturer && (
              <Link
                to="/manufacturers/$id"
                params={{ id: p.manufacturer.id }}
                className="link"
              >
                {p.manufacturer.name}
              </Link>
            )
          }
          description={p.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "software", label: "Software" },
        { value: "devices", label: "Devices", count: p.device_count },
        { value: "vms", label: "Virtual machines", count: p.vm_count },
        ...(vuln.enabled
          ? [
              {
                value: "vulnerabilities",
                label: "Vulnerabilities",
                count: openMatches,
              },
            ]
          : []),
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <div className="max-w-xl space-y-6">
          <PlatformFindings id={p.id} />
          <KvCard title="Platform" rows={rows} />
          <LifecycleCard item={p} title="OS lifecycle" />
          <EolCard platform={p} canEdit={scope.canChange} />
          <VulnerabilityMappingCard
            subject="platform"
            object={p}
            canEdit={scope.canChange}
          />
        </div>
      </DetailTab>
      <DetailTab value="software">
        <PlatformSoftwareTab platform={p} canEdit={scope.canChange} />
      </DetailTab>
      <DetailTab value="devices">
        <EmbeddedDeviceTable filter={{ platform: p.id }} />
      </DetailTab>
      <DetailTab value="vms">
        <EmbeddedVmTable
          filter={{ platform: p.id }}
          emptyText="No virtual machines run this platform."
        />
      </DetailTab>
      {vuln.enabled && (
        <DetailTab value="vulnerabilities">
          <VulnerabilitiesTab kind="platform" id={p.id} />
        </DetailTab>
      )}
      <DetailTab value="journal">
        <JournalPanel objectType="api.platform" objectId={p.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.platform" objectId={p.id} />
      </DetailTab>

      <PlatformDeleteDialog
        platform={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}
