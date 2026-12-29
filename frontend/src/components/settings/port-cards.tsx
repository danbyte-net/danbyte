import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { invalidatePortCounts } from "@/lib/port-utilization"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { FormCheckbox } from "@/components/forms/checkbox"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { FieldListEditor } from "@/components/settings/field-list-editor"
import { SettingsCard } from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"
import { apiErrorToast } from "@/lib/api-toast"

interface ComponentPopoverConfig {
  popover_fields: string[]
  is_default: boolean
  available: string[]
  defaults: string[]
}

/** Labels + hints for the server's vocabulary - an unknown key still renders
 * (raw), so a newly-added server field is never invisible here. */
const FIELD_META: Record<string, { label: string; hint?: string }> = {
  name: { label: "Name", hint: "With a link to the interface" },
  type: { label: "Type", hint: "Type of the interface or connector" },
  state: {
    label: "State",
    hint: "Disabled, no cable, or up with speed and cable medium",
  },
  peer: {
    label: "Far end",
    hint: "The device and port at the other end of the cable",
  },
  vlan: { label: "VLAN", hint: "Access VLAN, or a summary of the trunk" },
  live: {
    label: "Live status",
    hint: "Status and speed read by SNMP",
  },
  ips: {
    label: "IP addresses",
    hint: "Up to three addresses",
  },
  description: { label: "Description" },
  mac: { label: "MAC address" },
  mtu: { label: "MTU" },
  lag: { label: "LAG", hint: "The LAG the interface is in" },
  tags: { label: "Tags" },
}

const meta = (key: string) => FIELD_META[key] ?? { label: key }

/** What shows when somebody points at a port on a front or rear panel. */
export function PortPopupCard() {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["deployment-component-popover"],
    queryFn: () =>
      api<ComponentPopoverConfig>("/api/deployment/component-popover/"),
  })
  const [draft, setDraft] = useState<string[] | null>(null)
  const save = useMutation({
    mutationFn: (next: string[]) =>
      api<ComponentPopoverConfig>("/api/deployment/component-popover/", {
        method: "PUT",
        body: JSON.stringify({ popover_fields: next }),
      }),
    onSuccess: (data) => {
      qc.setQueryData(["deployment-component-popover"], data)
      void qc.invalidateQueries({ queryKey: ["component-popover"] })
      setDraft(null)
      toast.success("Saved")
    },
    onError: (e) => apiErrorToast(e),
  })
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />
  const { popover_fields: saved, defaults, available } = q.data
  const fields = draft ?? saved
  const same = (a: string[], b: string[]) => a.join() === b.join()
  return (
    <SettingsCard
      title="Port pop-up"
      description="What you see when you point at a port on a front or rear panel. Fields without a value are not shown."
      layout="plain"
      // Nothing chosen is the default on the server, not an empty window.
      onSave={() => save.mutate(same(fields, defaults) ? [] : fields)}
      dirty={!same(fields, saved)}
      saving={save.isPending}
      footer={
        <Button
          variant="ghost"
          size="sm"
          disabled={same(fields, defaults)}
          onClick={() => setDraft(defaults)}
        >
          Restore defaults
        </Button>
      }
    >
      <FieldListEditor
        value={fields}
        onChange={setDraft}
        editable
        meta={meta}
        groups={[{ title: "Fields", keys: available }]}
        available={available}
        empty="No fields. The default fields are shown."
      />
    </SettingsCard>
  )
}

/**
 * Which ports port utilization counts. Physical interfaces and front ports
 * always; virtual interfaces only when this is on. Deployment-wide, like the
 * faceplate knobs - the server reads it through
 * `core.effective_settings.port_count_virtual`.
 */
export function PortCountingCard() {
  const qc = useQueryClient()
  const { canManageDeployment } = useMe()
  const { data, save, savingKey } = useDeploymentSettings()
  const [countVirtual, setCountVirtual] = useState(false)

  useEffect(() => {
    if (data) setCountVirtual(data.port_count_virtual)
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Port counting"
      onSave={
        canManageDeployment
          ? () =>
              save.mutate(
                {
                  key: "port-counting",
                  patch: { port_count_virtual: countVirtual },
                },
                { onSuccess: () => invalidatePortCounts(qc) }
              )
          : undefined
      }
      dirty={countVirtual !== data.port_count_virtual}
      saving={savingKey === "port-counting"}
    >
      <FormCheckbox
        label="Count virtual interfaces as ports"
        checked={countVirtual}
        onChange={setCountVirtual}
        disabled={!canManageDeployment}
        info={
          <>
            Virtual interfaces are SVIs, LAGs, loopbacks, tunnels and
            subinterfaces. They rarely have a cable, so counting them makes the
            port use lower. Rear ports are never counted.
          </>
        }
      />
    </SettingsCard>
  )
}
