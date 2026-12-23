import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { VmForm } from "@/components/vm-form"
import { startedFrom, useAddressStart } from "@/components/discovery/add-host"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

export const Route = createFileRoute("/virtual-machines/new")({
  component: NewVmPage,
  // "Add as VM" on an address without a device or VM.
  validateSearch: (s: Record<string, unknown>): { address?: string } =>
    typeof s.address === "string" ? { address: s.address } : {},
})

function NewVmPage() {
  const nav = useNavigate()
  const { address } = Route.useSearch()
  const start = useAddressStart(address, "virtual-machine")
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Virtual machines", to: "/virtual-machines" },
        { label: "Add" },
      ]}
      title="Add virtual machine"
      subtitle={
        start.data
          ? startedFrom(start.data)
          : "A virtual machine running on a cluster."
      }
    >
      {start.isError ? (
        <QueryError error={start.error} />
      ) : address && !start.data ? (
        <Loading />
      ) : (
        <VmForm
          address={start.data}
          onSaved={(vm) =>
            nav({ to: "/virtual-machines/$id", params: { id: vm.id } })
          }
          onCancel={() =>
            address
              ? nav({ to: "/ips/$id", params: { id: address } })
              : nav({ to: "/virtual-machines", search: { device: undefined } })
          }
        />
      )}
    </EditPageShell>
  )
}
