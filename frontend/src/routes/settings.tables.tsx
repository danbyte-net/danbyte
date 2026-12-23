import { createFileRoute } from "@tanstack/react-router"

import { LayoutPresetsCard } from "@/components/settings/layout-presets-card"
import { SettingsPage, Shown } from "@/components/settings/settings-page"
import {
  SidebarDefaultCard,
  TableLayoutsCard,
} from "@/components/settings/table-cards"

export const Route = createFileRoute("/settings/tables")({
  component: () => (
    <SettingsPage page="tables">
      <div className="max-w-4xl space-y-4">
        <Shown card="tables.layouts">
          <TableLayoutsCard />
        </Shown>
        <Shown card="tables.presets">
          <LayoutPresetsCard />
        </Shown>
        <Shown card="tables.menu">
          <SidebarDefaultCard />
        </Shown>
      </div>
    </SettingsPage>
  ),
})
