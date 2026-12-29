import { useState } from "react"
import type { ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"

import { useMe } from "@/lib/use-me"
import { configMarks } from "@/components/compliance/use-config-marks"
import { configState, DeviceDriftPanel } from "@/components/device-drift-panel"
import {
  DeviceStoredConfigs,
  storedConfigs,
} from "@/components/device-stored-configs"
import { Loading } from "@/components/loading"
import {
  DeviceConfigBackups,
  useOxidizedLinks,
} from "@/components/oxidized/device-config-backups"

type Part = "oxidized" | "report" | "stored"

/** Which part comes first: the one the compliance rules check, else the first
 * that has a configuration. */
export function partsInOrder(checked: string, has: Set<Part>): Part[] {
  const usual: Part[] = ["oxidized", "stored", "report"]
  const rank = (p: Part) => {
    if (p === checked) return 0
    // The drift comes after the others, unless they have nothing.
    if (p === "report") return has.has(p) && has.size === 1 ? 1 : 3
    return has.has(p) ? 1 : 2
  }
  return usual.sort((a, b) => rank(a) - rank(b))
}

/** The configuration a device has: from Oxidized, stored here, or reported by
 * a runner, with its drift. */
export function DeviceConfiguration({
  deviceId,
  deviceName,
}: {
  deviceId: string
  deviceName: string
}) {
  const { canDo } = useMe()
  const mayRead = canDo("device", "view_config")
  const oxidized = useOxidizedLinks("device", deviceId)
  const stored = useQuery({ ...storedConfigs(deviceId), enabled: mayRead })
  const marks = useQuery({
    ...configMarks("device", deviceId),
    enabled: mayRead && canDo("compliancerule", "view"),
  })
  const report = useQuery({ ...configState(deviceId), enabled: mayRead })
  const waiting =
    oxidized.isLoading ||
    stored.isLoading ||
    marks.isLoading ||
    report.isLoading

  // Something that couldn't be read keeps its place, with the error.
  const has = new Set<Part>()
  if (oxidized.links?.length || oxidized.isError) has.add("oxidized")
  if (stored.data?.results.length || stored.isError) has.add("stored")
  if (report.data?.actual_config || report.isError) has.add("report")

  // As it was when the page opened: nothing moves while somebody reads.
  const [kept, setKept] = useState<{ id: string; checked: string }>()
  if (!waiting && kept?.id !== deviceId)
    setKept({ id: deviceId, checked: marks.data?.source ?? "" })

  if (mayRead && waiting) return <Loading />
  const none = !has.size
  const parts: Record<Part, ReactNode> = {
    oxidized: none ? null : (
      <DeviceConfigBackups key="oxidized" deviceId={deviceId} />
    ),
    stored: (
      <DeviceStoredConfigs
        key="stored"
        deviceId={deviceId}
        deviceName={deviceName}
        none={none}
        hint={
          oxidized.links ? "No Oxidized node is linked to this device." : ""
        }
      />
    ),
    report: <DeviceDriftPanel key="report" deviceId={deviceId} />,
  }
  return partsInOrder(kept?.checked ?? "", has).map((p) => parts[p])
}
