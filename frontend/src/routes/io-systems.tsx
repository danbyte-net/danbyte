import { createFileRoute, Outlet } from "@tanstack/react-router"

export const Route = createFileRoute("/io-systems")({
  component: () => <Outlet />,
})
