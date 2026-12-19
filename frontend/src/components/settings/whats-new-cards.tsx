import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { DeploymentSettings } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { WHATS_NEW_KEY, openWhatsNew } from "@/lib/whats-new"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SettingsCard } from "@/components/settings/settings-card"
import {
  useMarkWhatsNewSeen,
  useWhatsNew,
} from "@/components/whats-new/whats-new-dialog"

/** Settings → Updates: the deployment switch. Same right as the other
 * update settings (the page is for deployment admins). */
export function WhatsNewDeploymentCard() {
  const qc = useQueryClient()
  const settings = useQuery({
    queryKey: ["deployment-email"],
    queryFn: () => api<DeploymentSettings>("/api/deployment/email/"),
  })
  const [on, setOn] = useState(true)
  useEffect(() => {
    if (settings.data) setOn(settings.data.whats_new_enabled !== false)
  }, [settings.data])
  const save = useMutation({
    mutationFn: () =>
      api<DeploymentSettings>("/api/deployment/email/", {
        method: "PUT",
        body: JSON.stringify({ whats_new_enabled: on }),
      }),
    onSuccess: (data) => {
      qc.setQueryData(["deployment-email"], data)
      void qc.invalidateQueries({ queryKey: WHATS_NEW_KEY })
      toast.success("Saved")
    },
    onError: (e: unknown) => apiErrorToast(e, "Save failed"),
  })
  return (
    <SettingsCard
      title="What's new"
      onSave={() => save.mutate()}
      dirty={
        !!settings.data && on !== (settings.data.whats_new_enabled !== false)
      }
      saving={save.isPending}
    >
      {settings.isPending ? (
        <Loading />
      ) : settings.isError ? (
        <div className="p-4">
          <QueryError error={settings.error} />
        </div>
      ) : (
        <SwitchRow
          id="whats-new-deployment"
          hint="Off, nobody gets the dialog by itself; the user menu still opens it."
          checked={on}
          onChange={setOn}
        />
      )}
    </SettingsCard>
  )
}

/** Settings → Updates: every shipped release's highlights. */
export function PastHighlightsCard() {
  const state = useWhatsNew()
  const { formatDate } = useDateFormat()
  return (
    <SettingsCard
      title="Past highlights"
      layout="flush"
      footer={
        <Button size="sm" variant="outline" onClick={() => openWhatsNew()}>
          Show what&rsquo;s new
        </Button>
      }
    >
      {state.isPending ? (
        <Loading className="py-6" />
      ) : state.isError ? (
        <div className="p-4">
          <QueryError error={state.error} />
        </div>
      ) : !state.data.history.length ? (
        <p className="p-4 text-sm text-muted-foreground">No highlights yet.</p>
      ) : (
        <div className="divide-y divide-border">
          {state.data.history.map((r) => (
            <div key={r.version} className="px-4 py-3">
              <div className="flex items-baseline gap-2 text-[13px]">
                <span className="font-mono font-medium">{r.version}</span>
                {r.title && (
                  <span className="truncate text-muted-foreground">
                    {r.title}
                  </span>
                )}
                <span className="ml-auto shrink-0 text-xs text-muted-foreground tabular-nums">
                  {formatDate(r.date)}
                </span>
              </div>
              <ul className="mt-1.5 space-y-0.5 text-xs">
                {r.items.map((i) => (
                  <li key={i.title} className="truncate">
                    <span className="font-medium">{i.title}</span>
                    <span className="text-muted-foreground"> - {i.body}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </SettingsCard>
  )
}

/** Your preferences: the per-user switch. */
export function WhatsNewPrefCard() {
  const state = useWhatsNew()
  const mark = useMarkWhatsNewSeen()
  const [show, setShow] = useState(true)
  useEffect(() => {
    if (state.data) setShow(!state.data.muted)
  }, [state.data])
  const dirty = !!state.data && show === state.data.muted
  return (
    <SettingsCard
      title="What's new"
      onSave={() =>
        mark.mutate(
          { muted: !show, advance: false },
          { onSuccess: () => toast.success("Saved") }
        )
      }
      dirty={dirty}
      saving={mark.isPending}
      footer={
        <Button size="sm" variant="outline" onClick={() => openWhatsNew()}>
          Show what&rsquo;s new
        </Button>
      }
    >
      {state.isPending ? (
        <Loading />
      ) : state.isError ? (
        <div className="p-4">
          <QueryError error={state.error} />
        </div>
      ) : (
        <SwitchRow
          id="whats-new-mine"
          hint={
            state.data.enabled
              ? "The highlights open once after an update."
              : "Turned off for this install."
          }
          checked={show}
          onChange={setShow}
        />
      )}
    </SettingsCard>
  )
}

function SwitchRow({
  id,
  hint,
  checked,
  onChange,
}: {
  id: string
  hint: string
  checked: boolean
  onChange: (v: boolean) => void
}) {
  return (
    <div className="flex items-center justify-between gap-4">
      <div className="min-w-0">
        <label
          htmlFor={id}
          className="block text-[13px] font-medium whitespace-nowrap"
        >
          Show what&rsquo;s new after updates
        </label>
        <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p>
      </div>
      <Switch id={id} checked={checked} onCheckedChange={onChange} />
    </div>
  )
}
