import { useRef } from "react"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { trademarkNotice, VENDORS } from "@/lib/vendors"
import { Button } from "@/components/ui/button"
import { ChatModelCard } from "@/components/settings/chat-model-card"
import { SettingsGrid } from "@/components/settings/settings-card"
import { SettingsPage, Shown } from "@/components/settings/settings-page"
import { ToggleCard, ToggleCardGrid } from "@/components/settings/toggle-card"
import { VendorLogo } from "@/components/settings/vendor-logo"
import { PluginsSection } from "@/components/settings/plugins-section"
import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import { PreviewBadge } from "@/components/preview-badge"
import { useDiscoveryStatus } from "@/components/discovery/status"
import {
  INTEGRATION_CARDS,
  INTEGRATION_SETTINGS_KEY,
  afterIntegrationsSaved,
  getIntegrationSettings,
  putIntegrationSettings,
} from "@/components/settings/integration-catalog"

export const Route = createFileRoute("/settings/integrations")({
  component: () => (
    <SettingsPage
      page="integrations"
      tabs={[
        {
          value: "integrations",
          label: "Integrations",
          cards: <IntegrationCards assistant={false} />,
        },
        {
          value: "assistant",
          label: "Assistant",
          cards: (
            <>
              <IntegrationCards assistant />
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

/** The Discovery card's one button: the feature under Monitoring while it
 * is on, else the monitoring settings where its other switch lives. */
function DiscoveryLink({ home }: { home: boolean }) {
  return (
    <Button size="sm" variant="outline" asChild>
      {home ? (
        <Link to="/discovery">Discovery</Link>
      ) : (
        <Link to="/monitoring/settings" hash="host-discovery">
          Discovery
        </Link>
      )}
    </Button>
  )
}

/** What Danbyte talks to, one card each (#51).
 *
 * The switch was a row in a list, and the connection it governs was
 * configured on a different page in the main nav with nothing linking the
 * two. Now the card carries both, plus the vendor's name written the way its
 * owner asks for it. */
function IntegrationCards({ assistant }: { assistant: boolean }) {
  const { canManage } = useMe()
  const cards = INTEGRATION_CARDS.filter(
    (c) => ASSISTANT.has(c.key) === assistant
  )
  const qc = useQueryClient()
  const query = useQuery({
    queryKey: INTEGRATION_SETTINGS_KEY,
    queryFn: getIntegrationSettings,
    enabled: canManage,
  })

  const save = useMutation({
    mutationFn: putIntegrationSettings,
    onSuccess: (data) => {
      afterIntegrationsSaved(qc, data)
      // The tenant switch alone does not start discovery: say what else is
      // missing rather than leave it looking on.
      if (data.discovery_enabled && deploymentOffRef.current)
        toast.warning("Discovery is on for this tenant", {
          description:
            "It is off for the installation. An administrator turns it on under Monitoring → Settings → Host discovery.",
        })
      else toast.success("Saved")
    },
    onError: (e) => apiErrorToast(e),
  })
  const discovery = useDiscoveryStatus(canManage)
  const deploymentOffRef = useRef(false)
  deploymentOffRef.current =
    !!discovery.data && !discovery.data.deployment_enabled

  const settings = query.data
  // Discovery also needs the deployment switch, stored or set by
  // DANBYTE_DISCOVERY_ENABLED. It is changed under Monitoring → Settings
  // with the rest of discovery's settings; the card only says when it is off.
  const deploymentOff = discovery.data && !discovery.data.deployment_enabled
  const deploymentLocked = discovery.data?.deployment.source === "env"
  const notice = trademarkNotice(cards.flatMap((c) => c.names ?? []))

  return (
    <div className="max-w-5xl space-y-4">
      {query.isLoading && (
        <p className="text-sm text-muted-foreground">Loading…</p>
      )}

      {settings && (
        <>
          <ToggleCardGrid>
            {cards.map((card) => (
              <ToggleCard
                key={card.key}
                title={card.label}
                info={card.info}
                description={card.description}
                logo={<VendorLogo vendor={card.vendor} />}
                subtitle={
                  card.names &&
                  card.names.map((n) => VENDORS[n]?.display ?? n).join(" · ")
                }
                checked={settings[card.key]}
                disabled={save.isPending}
                onCheckedChange={(on) => save.mutate({ [card.key]: on })}
                badges={
                  card.key === "discovery_enabled" && deploymentOff ? (
                    <span className="inline-flex items-center gap-1">
                      <Badge variant="warning" className="whitespace-nowrap">
                        {deploymentLocked
                          ? "Off, set on the server"
                          : "Off for all tenants"}
                      </Badge>
                      <InfoTip>
                        {deploymentLocked
                          ? "DANBYTE_DISCOVERY_ENABLED on the Danbyte server turns discovery off for all tenants."
                          : "An administrator turns it on under Monitoring → Settings → Host discovery."}
                      </InfoTip>
                    </span>
                  ) : card.preview ? (
                    <PreviewBadge product={card.label} />
                  ) : undefined
                }
                action={
                  card.key === "discovery_enabled" ? (
                    <DiscoveryLink
                      home={!!settings.discovery_enabled && !deploymentOff}
                    />
                  ) : (
                    card.configure && (
                      <Button size="sm" variant="outline" asChild>
                        <Link to={card.configure.to}>
                          {card.configure.label}
                        </Link>
                      </Button>
                    )
                  )
                }
              />
            ))}
          </ToggleCardGrid>

          {notice && (
            <p className="max-w-prose text-[11px] text-muted-foreground">
              {notice}
            </p>
          )}
        </>
      )}
    </div>
  )
}
