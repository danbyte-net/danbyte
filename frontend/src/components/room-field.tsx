import { useQuery } from "@tanstack/react-query"

import { apiAll } from "@/lib/api-all"
import type { LocationOption, RoomOption } from "@/lib/api"
import { FormCombobox } from "@/components/forms"

/** The rooms of one location, as `?picker=1` rows. */
export function useRoomOptions(locationId: string | null) {
  return useQuery({
    queryKey: ["rooms-picker", locationId],
    queryFn: () =>
      apiAll<RoomOption>(`/api/rooms/?picker=1&location=${locationId}`),
    enabled: !!locationId,
    staleTime: 5 * 60_000,
  })
}

/** All rooms of a site, as `?picker=1` rows. */
export function useSiteRooms(siteId: string | null) {
  return useQuery({
    queryKey: ["rooms-picker", "site", siteId],
    queryFn: () => apiAll<RoomOption>(`/api/rooms/?picker=1&site=${siteId}`),
    enabled: !!siteId,
    staleTime: 5 * 60_000,
  })
}

/**
 * The Room picker on the device, rack and cabinet forms: the rooms of the
 * object's location, each as its colour badge. A room is in one location,
 * so the picker waits for one; the form clears the room when the location
 * changes (the server clears a room left behind too). With `site` it offers
 * all rooms of the site while no location is picked, and tells `onChange`
 * the location of the one picked.
 */
export function FormRoomCombobox({
  locationId,
  site,
  value,
  onChange,
  error,
}: {
  locationId: string | null
  site?: { id: string | null; locations: readonly LocationOption[] }
  value: string | null
  onChange: (id: string | null, locationId: string | null) => void
  error?: string
}) {
  const ofLocation = useRoomOptions(site ? null : locationId)
  const ofSite = useSiteRooms(site?.id ?? null)
  const rooms = site
    ? (ofSite.data?.results ?? []).filter(
        (r) => !locationId || r.location_id === locationId
      )
    : (ofLocation.data?.results ?? [])
  const waits = site ? !site.id : !locationId
  return (
    <FormCombobox
      label="Room"
      hint={site ? "optional" : "optional · within the location"}
      value={value}
      onChange={(id) =>
        onChange(id, rooms.find((r) => r.id === id)?.location_id ?? null)
      }
      options={rooms.map((r) => ({
        value: r.id,
        label: r.name,
        color: r.color || null,
        badge: true,
        hint: locationId
          ? undefined
          : site?.locations.find((l) => l.id === r.location_id)?.name,
      }))}
      noneLabel="No room"
      placeholder={
        waits ? `Pick a ${site ? "site" : "location"} first` : "Select a room…"
      }
      searchPlaceholder="Search rooms…"
      emptyText={`No rooms in this ${locationId ? "location" : "site"}.`}
      disabled={waits}
      error={error}
    />
  )
}
