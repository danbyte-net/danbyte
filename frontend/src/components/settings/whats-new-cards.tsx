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
import { FirstRows, FoldRow } from "@/components/settings/fold-row"
import { SettingsCard } from "@/components/settings/settings-card"
import { useWhatsNew } from "@/components/whats-new/whats-new-dialog"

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
    onError: (e: unknown) => apiErrorToast(e, "Could not save"),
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
          hint="Off: users can still open it from the user menu."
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
        <FirstRows rows={state.data.history}>
          {(r) => (
            <FoldRow
              key={r.version}
              label={
                <>
                  <span className="font-mono font-medium">{r.version}</span>
                  {r.title && (
                    <span className="truncate text-muted-foreground">
                      {r.title}
                    </span>
                  )}
                </>
              }
              trailing={
                <span className="num shrink-0 text-xs text-muted-foreground">
                  {formatDate(r.date)}
                </span>
              }
            >
              <ul className="list-disc space-y-1 pl-4 text-[13px] marker:text-muted-foreground">
                {r.items.map((i) => (
                  <li key={i.title}>
                    <span className="font-medium">{i.title}</span>
                    <span className="text-muted-foreground">: {i.body}</span>
                  </li>
                ))}
              </ul>
            </FoldRow>
          )}
        </FirstRows>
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
