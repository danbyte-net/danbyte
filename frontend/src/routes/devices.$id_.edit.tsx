import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useEffect, useRef, useState } from "react"

import { api } from "@/lib/api"
import type { Device } from "@/lib/api"
import { DeviceForm } from "@/components/device-form"
import type {
  DeviceFormDraft,
  DeviceFormHandle,
} from "@/components/device-form"
import { DeviceEditIps } from "@/components/device-edit-ips"
import { AssignIpDialog } from "@/components/assign-ip-dialog"
import type { AssignIpTarget } from "@/components/assign-ip-dialog"
import { RelatedObjectsStrip } from "@/components/related-objects-strip"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { PendingFieldsProvider } from "@/lib/pending-fields"
import { planSearch } from "@/lib/save-object"
import { clearFormDraft, putFormDraft, readFormDraft } from "@/lib/form-draft"
import { useCurrentHref } from "@/lib/return-to"
import { useMe } from "@/lib/use-me"

export const Route = createFileRoute("/devices/$id_/edit")({
  // Plan mode: ?plan=<taskId>&planBoard=<boardId> turns this form into
  // "record what changed on that task" instead of writing.
  validateSearch: (s: Record<string, unknown>) => planSearch(s),
  component: EditDevicePage,
})

function EditDevicePage() {
  const { id } = Route.useParams()
  const search = Route.useSearch()
  const nav = useNavigate()
  const { canDo } = useMe()
  const here = useCurrentHref()
  const q = useQuery({
    queryKey: ["device", id],
    queryFn: () => api<Device>(`/api/devices/${id}/`),
  })
  // Add IP parks the unsaved form here; coming back restores it once.
  const draftKey = `device-edit:${id}:${search.plan ?? ""}`
  const [draft] = useState(() => readFormDraft<DeviceFormDraft>(draftKey))
  useEffect(() => clearFormDraft(draftKey), [draftKey])
  const form = useRef<DeviceFormHandle>(null)
  const [assignTarget, setAssignTarget] = useState<AssignIpTarget | null>(null)
  const back = () => {
    clearFormDraft(draftKey)
    nav({ to: "/devices/$id", params: { id } })
  }
  // The form edits the device as the server has it when the page opens; a
  // later refetch (Assign IP changes its IP count) must not reset what was
  // typed, or the draft laid over it.
  const [seed, setSeed] = useState<Device | null>(null)
  if (!seed && q.data && !q.isFetching) setSeed(q.data)
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Devices", to: "/devices" },
        q.data
          ? { label: q.data.name, to: "/devices/$id", params: { id } }
          : { label: "…" },
        { label: "Edit" },
      ]}
      title={q.data ? `Edit ${q.data.name}` : "Edit device"}
    >
      {q.isError && <QueryError error={q.error} />}
      {!q.isError && !seed && <Loading />}
      <PendingFieldsProvider objectType="api.device" objectId={id}>
        {seed && (
          <>
            <RelatedObjectsStrip device={q.data ?? seed} />
            <DeviceForm
              device={seed}
              onSaved={(_, opts) => {
                if (!opts?.place) return back()
                clearFormDraft(draftKey)
                void nav({
                  to: "/floorplans/$id",
                  params: { id: opts.place.planId },
                  search: { place: id, mounting: opts.place.mount },
                })
              }}
              onCancel={back}
              draft={draft}
              handle={form}
              ipSection={
                <DeviceEditIps
                  deviceId={id}
                  deviceName={seed.name}
                  from={here}
                  plan={planSearch(search)}
                  canAssign={canDo("ipaddress", "change")}
                  canAdd={canDo("ipaddress", "add")}
                  onAssign={() =>
                    setAssignTarget({ deviceId: id, deviceName: seed.name })
                  }
                  onAdd={() => {
                    const snap = form.current?.snapshot()
                    if (snap) putFormDraft(draftKey, snap)
                  }}
                />
              }
            />
          </>
        )}
      </PendingFieldsProvider>
      <AssignIpDialog
        target={assignTarget}
        onOpenChange={(o) => !o && setAssignTarget(null)}
        stayOnPlan
      />
    </EditPageShell>
  )
}
