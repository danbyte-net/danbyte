import { createFileRoute } from "@tanstack/react-router"

import { CardLinesCard } from "@/components/settings/card-lines-card"
import { DeviceFieldsCard } from "@/components/settings/device-fields-card"
import {
  CableLengthsCard,
  CableWaysCard,
  TilePopoverCard,
} from "@/components/settings/floor-plan-cards"
import { FaceplatesCard } from "@/components/settings/general-cards"
import { PanelLayoutsCard } from "@/components/settings/panel-layouts-card"
import {
  PortCountingCard,
  PortPopupCard,
} from "@/components/settings/port-cards"
import { RackCapacityCard } from "@/components/settings/rack-capacity-card"
import { SavedConfigsCard } from "@/components/settings/saved-configs-card"
import { SettingsGrid } from "@/components/settings/settings-card"
import { SettingsPage, Shown } from "@/components/settings/settings-page"
import { BasemapCard, MapTilesCard } from "@/components/settings/site-map-cards"

export const Route = createFileRoute("/settings/devices")({
  component: () => (
    <SettingsPage
      page="devices"
      tabs={[
        {
          value: "devices",
          label: "Devices",
          cards: (
            <SettingsGrid>
              <DeviceFieldsCard />
              <RackCapacityCard />
              <SavedConfigsCard />
              <Shown card="devices.faceplates">
                <FaceplatesCard />
              </Shown>
              <Shown card="devices.port-counting">
                <PortCountingCard />
              </Shown>
              <Shown card="devices.port-popup">
                <PortPopupCard />
              </Shown>
            </SettingsGrid>
          ),
        },
        {
          value: "floor-plans",
          label: "Floor plans",
          cards: (
            <>
              <TilePopoverCard />
              <Shown card="devices.panels">
                <PanelLayoutsCard />
              </Shown>
              <SettingsGrid>
                <Shown card="devices.cable-lengths">
                  <CableLengthsCard />
                </Shown>
                <Shown card="devices.cable-routes">
                  <CableWaysCard />
                </Shown>
              </SettingsGrid>
            </>
          ),
        },
        { value: "topology", label: "Topology", cards: <CardLinesCard /> },
        {
          value: "site-map",
          label: "Site map",
          cards: (
            <SettingsGrid>
              <Shown card="devices.street-map">
                <BasemapCard />
              </Shown>
              <Shown card="devices.raster-tiles">
                <MapTilesCard />
              </Shown>
            </SettingsGrid>
          ),
        },
      ]}
    />
  ),
})
