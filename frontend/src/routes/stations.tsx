import { createFileRoute, Outlet } from "@tanstack/react-router"

export const Route = createFileRoute("/stations")({
  component: () => <Outlet />,
})
