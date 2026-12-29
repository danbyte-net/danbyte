import { createFileRoute, Outlet } from "@tanstack/react-router"

export const Route = createFileRoute("/on-call")({
  component: () => <Outlet />,
})
