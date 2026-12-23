import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/snmp-sensors")({
  ssr: false,
  beforeLoad: forward("/settings/snmp-sensors", "/monitoring/snmp", "sensors"),
})
