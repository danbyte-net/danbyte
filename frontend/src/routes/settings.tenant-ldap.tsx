import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/tenant-ldap")({
  beforeLoad: forward("/settings/tenant-ldap", "/settings/sign-in"),
})
