import { createFileRoute } from "@tanstack/react-router"

import { ObjectCompliancePage } from "@/components/compliance/object-compliance"

export const Route = createFileRoute("/devices/$id_/compliance")({
  component: DeviceCompliance,
})

function DeviceCompliance() {
  const { id } = Route.useParams()
  return <ObjectCompliancePage type="device" id={id} />
}
