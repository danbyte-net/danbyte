import { createFileRoute } from "@tanstack/react-router"

import { ObjectCompliancePage } from "@/components/compliance/object-compliance"

export const Route = createFileRoute("/devices/$id_/compliance")({
  component: () => (
    <ObjectCompliancePage type="device" id={Route.useParams().id} />
  ),
})
