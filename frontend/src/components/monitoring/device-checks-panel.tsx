import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { DeviceChecksResponse } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { apiErrorToast } from "@/lib/api-toast"
import { ExternalChips } from "./external-chips"
import { HistoryPanel } from "./history-panel"
import { MonitoredAddressSection } from "./monitored-addresses"
import { NotifyMeButton } from "./notify-me-button"
import { ZabbixHostPanel } from "./zabbix-host-panel"
import { PrtgMonitoringRow } from "@/components/prtg/monitoring-row"
import type { PrtgSync } from "@/lib/api"

/**
 * A device's Monitoring tab: its addresses with what their checks say, what
 * Zabbix and PRTG say about it beside that, never folded into it, and the
 * history. The monitoring bar's `?state=` filters the addresses.
 */
export function DeviceChecksPanel({
  deviceId,
  prtgSync,
}: {
  deviceId: string
  /** The device's PRTG setting, for the PRTG row's Exclude chip. */
  prtgSync?: PrtgSync
}) {
  const qc = useQueryClient()
  const checks = useQuery({
    queryKey: ["device-checks", deviceId],
    queryFn: () =>
      api<DeviceChecksResponse>(`/api/monitoring/devices/${deviceId}/checks/`),
  })
  const confirmCalm = useMutation({
    mutationFn: () =>
      api<{ cleared: number }>(
        `/api/monitoring/devices/${deviceId}/flapping/clear/`,
        { method: "POST", body: "{}" }
      ),
    onSuccess: (d) => {
      toast.success(
        d.cleared === 1
          ? "Confirmed not flapping"
          : `Confirmed ${d.cleared} checks`
      )
      qc.invalidateQueries({ queryKey: ["device-checks", deviceId] })
      qc.invalidateQueries({ queryKey: ["monitored-addresses"] })
      qc.invalidateQueries({ queryKey: ["monitoring-flapping"] })
      // Every list's monitoring column reads the same roll-up.
      qc.invalidateQueries({
        predicate: (q) => String(q.queryKey[0]).endsWith("-mon-status"),
      })
    },
    onError: (err) => apiErrorToast(err),
  })

  const data = checks.data
  const flapping = data?.rollup.flapping ?? 0
  return (
    <div className="space-y-6">
      <MonitoredAddressSection
        scope={{ device: deviceId }}
        omit={OMIT}
        empty="Checks run on addresses. Give this device an address to monitor it."
        // What another system says about the device as a whole.
        badge={
          data && (
            <ExternalChips
              entry={{ ...data, status: null, flapping: undefined }}
            />
          )
        }
        actions={
          <>
            {flapping > 0 && (
              <Button
                writes="POST /api/monitoring/devices/{}/flapping/clear/"
                variant="outline"
                size="sm"
                onClick={() => confirmCalm.mutate()}
                disabled={confirmCalm.isPending}
              >
                {confirmCalm.isPending ? "Confirming…" : "Confirm not flapping"}
              </Button>
            )}
            <NotifyMeButton device={deviceId} />
          </>
        }
      />
      {/* A host Zabbix watches is worth showing even before Danbyte monitors
          any of its addresses itself. */}
      <ZabbixHostPanel scope={{ device: deviceId }} />
      <DevicePrtgRow deviceId={deviceId} prtgSync={prtgSync} />
      {(data?.rollup.monitored_ips ?? 0) > 0 && (
        <HistoryPanel scope={{ device: deviceId }} />
      )}
    </div>
  )
}

const OMIT = ["device" as const]

/** The PRTG row, linking to the device's Sensors tab. */
function DevicePrtgRow({
  deviceId,
  prtgSync,
}: {
  deviceId: string
  prtgSync?: PrtgSync
}) {
  return (
    <PrtgMonitoringRow
      parent={{ device: deviceId }}
      prtgSync={prtgSync}
      sensorsLink={(children, state) => (
        <Link
          to="/devices/$id"
          params={{ id: deviceId }}
          search={{ tab: "sensors", state }}
          className="inline-flex"
        >
          {children}
        </Link>
      )}
    />
  )
}
