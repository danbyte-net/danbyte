import { Link } from "@tanstack/react-router"
import { Check } from "lucide-react"

import type { ModelPackDetail } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Loading } from "@/components/loading"
import { useModelPack } from "@/components/model-pack-install-dialog"
import { packLabel } from "@/components/columns/model-pack-columns"
import { INTEGRATION_CARDS } from "@/components/settings/integration-catalog"

import { ChecklistItems, useChecklist } from "./checklist"
import type { SetupController } from "./use-setup"

/** A started pack's state, as the user should read it. */
export function packState(p: ModelPackDetail | undefined): {
  label: string
  variant: "secondary" | "success" | "warning" | "destructive" | "info"
} {
  if (!p) return { label: "Starting…", variant: "secondary" }
  if (p.status === "installed")
    return { label: "Installed", variant: "success" }
  if (p.status === "installing")
    return { label: "Installing…", variant: "info" }
  if (p.status === "checking")
    return { label: "Checking…", variant: "secondary" }
  if (p.status === "failed" || p.status === "refused")
    return { label: "Failed", variant: "destructive" }
  const auto = p.report.auto?.state
  if (auto === "waiting") return { label: "Queued", variant: "secondary" }
  if (auto === "installing") return { label: "Installing…", variant: "info" }
  return { label: "Needs review", variant: "warning" }
}

function PackLine({ id }: { id: string }) {
  const q = useModelPack(id)
  const p = q.data
  const s = packState(p)
  return (
    <li className="flex items-center gap-2 py-1.5 text-sm">
      <span className="min-w-0 flex-1 truncate">
        {p ? `${packLabel(p)} ${p.version}`.trim() : "Pack"}
      </span>
      <Badge variant={s.variant} className="whitespace-nowrap">
        {s.label}
      </Badge>
      {s.label === "Needs review" && p && (
        <Link
          to="/settings/device-library/packs/$id"
          params={{ id: p.id }}
          className="link text-xs whitespace-nowrap"
        >
          Review
        </Link>
      )}
    </li>
  )
}

/** Done: what was set, the packs installing, then the getting-started list. */
export function DoneStep({ c }: { c: SetupController }) {
  const { draft, state, integrations } = c
  const checklist = useChecklist()
  const labels = new Map(
    (state.data?.interest_choices ?? []).map((i) => [i.id, i.label])
  )
  const turnedOn = INTEGRATION_CARDS.filter(
    (card) => draft.integrations[card.key] ?? integrations.data?.[card.key]
  ).map((card) => card.label)
  const summary: [string, string][] = []
  if (state.data?.deployment)
    summary.push([
      "Connectivity",
      draft.online
        ? `Online${draft.autoUpdate ? ", automatic updates" : ""}`
        : "Offline",
    ])
  if (state.data?.tenant && draft.interests.length)
    summary.push([
      "Use",
      draft.interests.map((i) => labels.get(i) ?? i).join(", "),
    ])
  if (draft.createdSite)
    summary.push([
      "Site",
      draft.createdSite.name +
        (draft.createdLocation ? ` · ${draft.createdLocation}` : ""),
    ])
  if (draft.madeGroups.length)
    summary.push(["Groups", draft.madeGroups.join(", ")])
  if (turnedOn.length) summary.push(["Integrations", turnedOn.join(", ")])
  const started = Object.values(draft.startedPacks)

  return (
    <div className="space-y-5">
      {summary.length > 0 && (
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm">
          {summary.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="flex items-center gap-1.5 whitespace-nowrap text-muted-foreground">
                <Check className="size-3.5 text-emerald-600 dark:text-emerald-400" />
                {k}
              </dt>
              <dd className="truncate">{v}</dd>
            </div>
          ))}
        </dl>
      )}

      {started.length > 0 && (
        <div>
          <p className="text-xs font-medium text-muted-foreground">Packs</p>
          <ul className="divide-y divide-border">
            {started.map((id) => (
              <PackLine key={id} id={id} />
            ))}
          </ul>
        </div>
      )}

      <div>
        <p className="text-xs font-medium text-muted-foreground">
          Getting started
        </p>
        {checklist.isLoading ? (
          <Loading />
        ) : checklist.data && checklist.data.total > 0 ? (
          <ChecklistItems items={checklist.data.items} />
        ) : (
          <p className="py-2 text-sm text-muted-foreground">
            Nothing to set up.
          </p>
        )}
      </div>
    </div>
  )
}
