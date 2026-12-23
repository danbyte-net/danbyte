import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/ldap")({
  beforeLoad: forward("/settings/ldap", "/settings/sign-in"),
})
