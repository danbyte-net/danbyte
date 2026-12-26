import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/plugins")({
  ssr: false,
  beforeLoad: forward("/settings/plugins", "/settings/integrations", "plugins"),
})
