import { useMemo } from "react"
import { Link } from "@tanstack/react-router"

import { RISK_LABELS, RISK_LEVELS } from "@/lib/site-overview"
import { overviewScope, useSitesOverview } from "@/lib/use-sites-overview"
import { RISK_VARIANT } from "@/components/columns/site-overview-columns"
import { FormCheckbox } from "@/components/forms"
import { MiniMap } from "@/components/site-map/mini-map"
import { Badge } from "@/components/ui/badge"
import { useMe } from "@/lib/use-me"

export interface OsmMapConfig {
  /** Colour the site markers by the Sites overview's risk. */
  risk?: boolean
}

// Dashboard widget: a real OSM mini-map of your sites, devices, cables, and
// connections, with a corner link into the full Site map. By risk, the sites
// of the board's scope take their level's colour and the map opens on them.
export function OsmMapWidget({
  config,
  editing,
  setConfig,
  scope,
}: {
  config?: OsmMapConfig
  editing?: boolean
  setConfig?: (c: OsmMapConfig) => void
  scope?: string
}) {
  const { canDo } = useMe()
  const allowed = canDo("site", "view")
  const byRisk = config?.risk === true
  const q = useSitesOverview(scope, {
    enabled: allowed && byRisk,
    staleTime: 60_000,
  })
  const levels = useMemo(
    () =>
      byRisk && q.data
        ? new Map(q.data.results.map((r) => [r.id, r.risk.level]))
        : undefined,
    [byRisk, q.data]
  )
  // Hidden entirely without site-view - no empty map, no link into a page the
  // user can't use.
  if (!allowed) return null
  return (
    <div className="flex h-full min-h-40 flex-col gap-2">
      {editing && (
        <FormCheckbox
          label="Color by risk"
          checked={byRisk}
          onChange={(risk) => setConfig?.({ ...config, risk })}
        />
      )}
      <div className="relative min-h-0 flex-1 overflow-hidden">
        <MiniMap
          className="h-full w-full"
          siteRisk={levels}
          frameRiskSites={!!overviewScope(scope)}
        />
        {levels && (
          <div className="absolute top-2 left-2 z-[500] flex gap-1 rounded-md border border-border bg-background/85 p-1 backdrop-blur">
            {RISK_LEVELS.map((level) => (
              <Badge key={level} variant={RISK_VARIANT[level]}>
                {RISK_LABELS[level]}
              </Badge>
            ))}
          </div>
        )}
        <Link
          to="/site-map"
          className="absolute right-2 bottom-2 z-[500] rounded-md border border-border bg-background/85 px-2 py-1 text-[11px] backdrop-blur hover:bg-background"
        >
          Open map →
        </Link>
      </div>
    </div>
  )
}
