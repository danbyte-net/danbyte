import { createFileRoute, Outlet } from "@tanstack/react-router"

// Layout-only route for the /prefix-roles branch (IPAM → Prefix roles). The
// list lives in prefix-roles.index.tsx.
export const Route = createFileRoute("/prefix-roles")({
  component: () => <Outlet />,
})
