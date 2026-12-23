import { useRef } from "react"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { apiErrorToast } from "@/lib/api-toast"
import { cardAnchor } from "@/lib/card-anchor"
import { toSetting } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"
import { trademarkNotice, VENDORS } from "@/lib/vendors"
import { PageGate } from "@/components/change-sets/write-gate"
import { useDiscoveryStatus } from "@/components/discovery/status"
import { Loading } from "@/components/loading"
import { PreviewBadge } from "@/components/preview-badge"
import { QueryError } from "@/components/query-error"
import { CardDocs } from "@/components/settings/card-docs"
import { ChatModelCard } from "@/components/settings/chat-model-card"
import {
  INTEGRATION_CARDS,
  INTEGRATION_SETTINGS_KEY,
  afterIntegrationsSaved,
  getIntegrationConnections,
  getIntegrationSettings,
  putIntegrationSettings,
} from "@/components/settings/integration-catalog"
import type {
  ConnectionState,
  IntegrationCard,
} from "@/components/settings/integration-catalog"
import { PluginsSection } from "@/components/settings/plugins-section"
import { SettingsGrid } from "@/components/settings/settings-card"
import { SettingsPage, Shown } from "@/components/settings/settings-page"
import { VendorLogo } from "@/components/settings/vendor-logo"
import { TimeCell } from "@/components/cells/time-ago"
import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { Switch } from "@/components/ui/switch"

export const Route = createFileRoute("/settings/integrations")({
  component: () => (
    <SettingsPage
      page="integrations"
      tabs={[
        {
          value: "integrations",
          label: "Integrations",
          cards: <IntegrationTable assistant={false} />,
        },
        {
          value: "assistant",
          label: "Assistant",
          cards: (
            <>
              <IntegrationTable assistant />
              <SettingsGrid>
                <Shown card="integrations.model">
                  <ChatModelCard />
                </Shown>
              </SettingsGrid>
            </>
          ),
        },
        { value: "plugins", label: "Plugins", cards: <PluginsSection /> },
      ]}
    />
  ),
})

const ASSISTANT = new Set([
  "ai_access_enabled",
  "ai_writes_enabled",
  "ai_chat_enabled",
])

/** Whether an integration works, in a word. */
function State({ on, c }: { on: boolean; c?: ConnectionState }) {
  if (!on) return <Badge variant="secondary">Off</Badge>
  if (!c) return <Badge variant="success">On</Badge>
  if (!c.count) return <Badge variant="warning">No connection</Badge>
  if (c.failed)
    return (
      <Badge variant="destructive">
        {c.count === 1 ? "Failed" : `${c.failed} of ${c.count} failed`}
      </Badge>
    )
  if (c.off === c.count) return <Badge variant="secondary">Turned off</Badge>
  if (!c.last_at) return <Badge variant="secondary">Not read yet</Badge>
  return <Badge variant="success">Working</Badge>
}

/** What Danbyte talks to, one row each (#51): whether it is on for this
 * tenant, whether it works, and where its connection is. */
function IntegrationTable({ assistant }: { assistant: boolean }) {
  const { canManage } = useMe()
  const qc = useQueryClient()
  const query = useQuery({
    queryKey: INTEGRATION_SETTINGS_KEY,
    queryFn: getIntegrationSettings,
    enabled: canManage,
  })
  const connections = useQuery({
    queryKey: ["integration-connections"],
    queryFn: getIntegrationConnections,
    enabled: canManage && !assistant,
  })
  // Discovery also needs the switch for all tenants, stored or set by
  // DANBYTE_DISCOVERY_ENABLED. It is changed on the Host discovery card.
  const discovery = useDiscoveryStatus(canManage)
  const deploymentOff = !!discovery.data && !discovery.data.deployment_enabled
  const locked = discovery.data?.deployment.source === "env"
  const deploymentOffRef = useRef(false)
  deploymentOffRef.current = deploymentOff

  const save = useMutation({
    mutationFn: putIntegrationSettings,
    onSuccess: (data) => {
      afterIntegrationsSaved(qc, data)
      // The tenant switch alone does not start discovery: say what else is
      // missing rather than leave it looking on.
      if (data.discovery_enabled && deploymentOffRef.current)
        toast.warning("Discovery is on for this tenant", {
          description:
            "It is off for the installation. An administrator turns it on under Settings → Monitoring → Discovery.",
        })
      else toast.success("Saved")
    },
    onError: (e) => apiErrorToast(e),
  })

  const settings = query.data
  if (query.error) return <QueryError error={query.error} />
  if (!settings) return <Loading />
  const cards = INTEGRATION_CARDS.filter(
    (c) => ASSISTANT.has(c.key) === assistant
  )
  const notice = trademarkNotice(cards.flatMap((c) => c.names ?? []))

  const columns: SimpleColumn<IntegrationCard>[] = [
    {
      id: "name",
      header: "Name",
      flex: true,
      cell: (card) => (
        <div
          id={cardAnchor(card.label)}
          className="flex scroll-mt-6 items-center gap-3 py-1"
        >
          <VendorLogo vendor={card.vendor} className="size-7" />
          <div className="min-w-0">
            <div className="flex items-center gap-1.5">
              <span className="font-medium whitespace-nowrap">
                {card.label}
              </span>
              <InfoTip>{card.info}</InfoTip>
              <CardDocs title={card.label} />
              {card.preview && <PreviewBadge product={card.label} />}
              {/* The product's name as its owner writes it. */}
              {card.names && (
                <span className="truncate text-xs text-muted-foreground">
                  {card.names.map((n) => VENDORS[n]?.display ?? n).join(" · ")}
                </span>
              )}
            </div>
            <p className="text-xs whitespace-normal text-muted-foreground">
              {card.description}
            </p>
          </div>
        </div>
      ),
    },
    {
      id: "state",
      header: "State",
      cell: (card) =>
        card.key === "discovery_enabled" && deploymentOff ? (
          <span className="inline-flex items-center gap-1">
            <Badge variant="warning" className="whitespace-nowrap">
              {locked ? "Off, set on the server" : "Off for all tenants"}
            </Badge>
            <InfoTip>
              {locked
                ? "DANBYTE_DISCOVERY_ENABLED on the Danbyte server turns discovery off for all tenants."
                : "An administrator turns it on under Settings → Monitoring → Discovery."}
            </InfoTip>
          </span>
        ) : (
          <State on={settings[card.key]} c={connections.data?.[card.key]} />
        ),
    },
    {
      id: "connection",
      header: assistant ? "" : "Connection",
      cell: (card) => {
        if (card.key === "discovery_enabled")
          return settings.discovery_enabled && !deploymentOff ? (
            <Link to="/discovery" className="hover:underline">
              Discovery
            </Link>
          ) : (
            <Link
              {...toSetting("monitoring.host-discovery")}
              className="hover:underline"
            >
              Settings
            </Link>
          )
        // The page of an integration that is off does not open.
        if (!card.configure || !settings[card.key]) return null
        const c = connections.data?.[card.key]
        return (
          <Link
            to={card.configure.to as never}
            hash={card.configure.hash}
            className="whitespace-nowrap hover:underline"
          >
            {c && c.count > 1
              ? `${c.count} connections`
              : c?.name || (c ? "Add connection" : card.configure.label)}
          </Link>
        )
      },
    },
    ...(assistant
      ? []
      : [
          {
            id: "last",
            header: "Last read",
            cell: (card: IntegrationCard) => {
              const at = connections.data?.[card.key]?.last_at
              return at && settings[card.key] ? <TimeCell iso={at} /> : null
            },
          },
        ]),
    {
      id: "on",
      header: "On",
      align: "right",
      // Room for the switch's own margin of touch.
      className: "pr-4",
      cell: (card) => (
        <PageGate>
          <Switch
            checked={settings[card.key]}
            disabled={save.isPending}
            onCheckedChange={(on) => save.mutate({ [card.key]: on })}
            aria-label={card.label}
          />
        </PageGate>
      ),
    },
  ]

  return (
    <div className="max-w-[62.5rem] space-y-3">
      <SimpleTable columns={columns} data={cards} getRowKey={(c) => c.key} />
      {notice && (
        <p className="max-w-prose text-[11px] text-muted-foreground">
          {notice}
        </p>
      )}
    </div>
  )
}
