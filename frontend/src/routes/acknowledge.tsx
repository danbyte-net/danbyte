import { createFileRoute } from "@tanstack/react-router"

import { AcknowledgePage } from "@/components/oncall/acknowledge-page"

export const Route = createFileRoute("/acknowledge")({
  component: AcknowledgePage,
})
