import { createFileRoute } from "@tanstack/react-router"

import {
  ObjectCompliancePage,
  isCompliantType,
} from "@/components/compliance/object-compliance"
import { EmptyState } from "@/components/empty-state"

export const Route = createFileRoute("/compliance_/$type/$id")({
  component: Page,
})

function Page() {
  const { type, id } = Route.useParams()
  return isCompliantType(type) ? (
    <ObjectCompliancePage type={type} id={id} />
  ) : (
    <EmptyState title="Nothing here." />
  )
}
