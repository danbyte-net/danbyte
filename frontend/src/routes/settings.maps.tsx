import { createFileRoute } from "@tanstack/react-router"
import { useEffect, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"

import { useMe } from "@/lib/use-me"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import type { MapLabelLanguage } from "@/lib/api"
import { LABEL_LANGUAGE_OPTIONS } from "@/components/site-map/vector-style"
import { InfoTip } from "@/components/ui/info-tip"
import { Loading } from "@/components/loading"
import {
  SettingsCard,
  SettingsGrid,
  SettingsHeader,
  SettingsRow,
} from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"

export const Route = createFileRoute("/settings/maps")({
  component: MapsPage,
})

function MapsPage() {
  const { canManageDeployment, isLoading } = useMe()
  if (isLoading) return <Loading />
  if (!canManageDeployment) {
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )
  }
  return (
    <div className="space-y-6">
      <SettingsHeader title="Site map" />
      <SettingsGrid>
        <BasemapCard />
        <MapTilesCard />
      </SettingsGrid>
    </div>
  )
}

function MapTilesCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [tileUrl, setTileUrl] = useState("")
  const [tileAttrib, setTileAttrib] = useState("")
  const [satUrl, setSatUrl] = useState("")
  const [satAttrib, setSatAttrib] = useState("")

  useEffect(() => {
    if (data) {
      setTileUrl(data.map_tile_url ?? "")
      setTileAttrib(data.map_tile_attribution ?? "")
      setSatUrl(data.map_satellite_url ?? "")
      setSatAttrib(data.map_satellite_attribution ?? "")
    }
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Raster tiles"
      badge={
        <InfoTip>
          The OpenStreetMap servers are for light use only. For heavy use, set
          up your own tile server. Also add the host of your tile server to
          img-src in the nginx site.
        </InfoTip>
      }
      description="Used when the map type is Raster tiles, and in browsers without WebGL."
      onSave={() =>
        save.mutate({
          key: "tiles",
          patch: {
            map_tile_url: tileUrl.trim(),
            map_tile_attribution: tileAttrib.trim(),
            map_satellite_url: satUrl.trim(),
            map_satellite_attribution: satAttrib.trim(),
          },
        })
      }
      dirty={
        tileUrl !== (data.map_tile_url ?? "") ||
        tileAttrib !== (data.map_tile_attribution ?? "") ||
        satUrl !== (data.map_satellite_url ?? "") ||
        satAttrib !== (data.map_satellite_attribution ?? "")
      }
      saving={savingKey === "tiles"}
      layout="rows"
    >
      <SettingsRow
        label="Tile URL"
        hint="Must start with https and contain {z}, {x} and {y}. Empty uses OpenStreetMap."
        htmlFor="map-tile-url"
      >
        <Input
          id="map-tile-url"
          value={tileUrl}
          onChange={(e) => setTileUrl(e.target.value)}
          placeholder="https://tiles.example.com/{z}/{x}/{y}.png"
          className="font-mono text-[12px]"
          spellCheck={false}
        />
      </SettingsRow>
      <SettingsRow
        label="Attribution"
        hint="Shown on the map. Most providers require it."
        htmlFor="map-tile-attribution"
      >
        <Input
          id="map-tile-attribution"
          value={tileAttrib}
          onChange={(e) => setTileAttrib(e.target.value)}
          placeholder='&copy; <a href="…">My tiles</a>'
          className="font-mono text-[12px]"
          spellCheck={false}
        />
      </SettingsRow>
      <SettingsRow
        label="Satellite URL"
        hint="Empty uses Esri World Imagery."
        htmlFor="map-satellite-url"
      >
        <Input
          id="map-satellite-url"
          value={satUrl}
          onChange={(e) => setSatUrl(e.target.value)}
          placeholder="https://tiles.example.com/sat/{z}/{y}/{x}"
          className="font-mono text-[12px]"
          spellCheck={false}
        />
      </SettingsRow>
      <SettingsRow
        label="Satellite attribution"
        hint="Shown with the satellite map."
        htmlFor="map-satellite-attribution"
      >
        <Input
          id="map-satellite-attribution"
          value={satAttrib}
          onChange={(e) => setSatAttrib(e.target.value)}
          placeholder="Tiles &copy; Esri …"
          className="font-mono text-[12px]"
          spellCheck={false}
        />
      </SettingsRow>
    </SettingsCard>
  )
}

// #467: vector tiles are drawn by the browser with the style that ships with
// Danbyte, so the labels can be in the reader's language.
function BasemapCard() {
  const qc = useQueryClient()
  const { data, save, savingKey } = useDeploymentSettings()
  const [kind, setKind] = useState<"raster" | "vector">("raster")
  const [url, setUrl] = useState("")
  const [attrib, setAttrib] = useState("")
  const [labels, setLabels] = useState<MapLabelLanguage>("en")

  useEffect(() => {
    if (data) {
      setKind(data.map_basemap ?? "raster")
      setUrl(data.map_vector_url ?? "")
      setAttrib(data.map_vector_attribution ?? "")
      setLabels(data.map_label_language ?? "en")
    }
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Street map"
      badge={
        <InfoTip>
          Vector tiles can show labels in English, the local language or the
          language of the user. Browsers without WebGL show raster tiles. Add
          the tile host to connect-src in the nginx site.
        </InfoTip>
      }
      onSave={() =>
        save.mutate(
          {
            key: "basemap",
            patch: {
              map_basemap: kind,
              map_vector_url: url.trim(),
              map_vector_attribution: attrib.trim(),
              map_label_language: labels,
            },
          },
          { onSuccess: () => qc.invalidateQueries({ queryKey: ["site-map"] }) }
        )
      }
      dirty={
        kind !== data.map_basemap ||
        url !== (data.map_vector_url ?? "") ||
        attrib !== (data.map_vector_attribution ?? "") ||
        labels !== data.map_label_language
      }
      saving={savingKey === "basemap"}
      layout="rows"
    >
      <SettingsRow label="Map type" htmlFor="map-basemap">
        <Select
          value={kind}
          onValueChange={(v) => setKind(v as "raster" | "vector")}
        >
          <SelectTrigger id="map-basemap" className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="vector">Vector tiles</SelectItem>
            <SelectItem value="raster">Raster tiles</SelectItem>
          </SelectContent>
        </Select>
      </SettingsRow>
      <SettingsRow
        label="Vector tile URL"
        hint="URL of a TileJSON or style file, with https. Empty uses OpenStreetMap."
        htmlFor="map-vector-url"
      >
        <Input
          id="map-vector-url"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://vector.openstreetmap.org/shortbread_v1/tilejson.json"
          className="font-mono text-[12px]"
          spellCheck={false}
        />
      </SettingsRow>
      <SettingsRow
        label="Attribution"
        hint="Empty uses the OpenStreetMap credit."
        htmlFor="map-vector-attribution"
      >
        <Input
          id="map-vector-attribution"
          value={attrib}
          onChange={(e) => setAttrib(e.target.value)}
          placeholder='&copy; <a href="…">My tiles</a>'
          className="font-mono text-[12px]"
          spellCheck={false}
        />
      </SettingsRow>
      <SettingsRow
        label="Label language"
        hint="Users can choose another language."
        htmlFor="map-label-language"
      >
        <Select
          value={labels}
          onValueChange={(v) => setLabels(v as MapLabelLanguage)}
        >
          <SelectTrigger id="map-label-language" className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {LABEL_LANGUAGE_OPTIONS.map((o) => (
              <SelectItem key={o.value} value={o.value}>
                {o.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </SettingsRow>
    </SettingsCard>
  )
}
