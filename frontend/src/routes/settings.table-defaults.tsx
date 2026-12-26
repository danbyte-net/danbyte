import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/table-defaults")({
  ssr: false,
  beforeLoad: forward("/settings/table-defaults", "/settings/tables"),
})
