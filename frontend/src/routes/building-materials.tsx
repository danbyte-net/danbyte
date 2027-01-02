import { createFileRoute, Outlet } from "@tanstack/react-router"

// Layout-only route for the /building-materials branch (Organization →
// Building materials). The list lives in building-materials.index.tsx.
export const Route = createFileRoute("/building-materials")({
  component: () => <Outlet />,
})
