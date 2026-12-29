import { toast } from "sonner"
import { useQuery } from "@tanstack/react-query"
import { Link, createFileRoute, useNavigate } from "@tanstack/react-router"

import { DeviceForm } from "@/components/device-form"
import { startedFrom, useAddressStart } from "@/components/discovery/add-host"
import { EditPageShell } from "@/components/edit-page-shell"
import { Spinner } from "@/components/ui/spinner"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { api } from "@/lib/api"
import type { Device, NeighborDetail } from "@/lib/api"
import { useCloneSeed } from "@/lib/use-clone"
import { planSearch, type PlanSearch } from "@/lib/save-object"

export const Route = createFileRoute("/devices/new")({
  component: NewDevicePage,
  // "+ Add here" on an empty rack unit, or "Add device" on a cabinet's rail,
  // arrives with placement pre-chosen; "Clone" arrives with ?clone=<source id>.
  validateSearch: (
    s: Record<string, unknown>
  ): {
    rack?: string
    position?: number
    face?: "front" | "rear"
    mount?: "side_left" | "side_right"
    device_type?: string
    site?: string
    cabinet?: string
    din_rail?: string
    din_offset?: number
    clone?: string
    profile?: string
    neighbour?: string
    address?: string
  } & PlanSearch => ({
    ...(typeof s.rack === "string" ? { rack: s.rack } : {}),
    ...(s.mount === "side_left" || s.mount === "side_right"
      ? { mount: s.mount }
      : {}),
    ...(typeof s.device_type === "string"
      ? { device_type: s.device_type }
      : {}),
    ...(typeof s.site === "string" ? { site: s.site } : {}),
    ...(typeof s.cabinet === "string" ? { cabinet: s.cabinet } : {}),
    ...(typeof s.din_rail === "string" ? { din_rail: s.din_rail } : {}),
    ...((typeof s.din_offset === "number" ||
      typeof s.din_offset === "string") &&
    Number.isFinite(Number(s.din_offset))
      ? { din_offset: Number(s.din_offset) }
      : {}),
    ...(typeof s.position === "number" || typeof s.position === "string"
      ? { position: Number(s.position) }
      : {}),
    ...(s.face === "front" || s.face === "rear" ? { face: s.face } : {}),
    ...(typeof s.clone === "string" ? { clone: s.clone } : {}),
    // "Add device" on a device profile's page: the profile starts picked.
    ...(typeof s.profile === "string" ? { profile: s.profile } : {}),
    // "Add this device" on a neighbour nobody documented (#581).
    ...(typeof s.neighbour === "string" ? { neighbour: s.neighbour } : {}),
    // "Add as device" on an address without one.
    ...(typeof s.address === "string" ? { address: s.address } : {}),
    ...planSearch(s),
  }),
})

function NewDevicePage() {
  const nav = useNavigate()
  const {
    rack,
    position,
    face,
    mount,
    device_type,
    site,
    cabinet,
    din_rail,
    din_offset,
    clone,
    profile,
    neighbour,
    address,
  } = Route.useSearch()
  const startQ = useAddressStart(address, "device")
  const start = startQ.data
  const neighborQ = useQuery({
    queryKey: ["neighbour", neighbour],
    queryFn: () =>
      api<NeighborDetail>(`/api/monitoring/neighbors/${neighbour}/`),
    enabled: !!neighbour,
    // The form starts from it once: a refetch must not be waited for.
    staleTime: 0,
    refetchOnWindowFocus: false,
  })
  const seen = neighborQ.data
  const cloneQ = useCloneSeed<Partial<Device>>("devices", clone)
  const cloning = !!clone

  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Devices", to: "/devices" },
        { label: cloning ? "Clone" : "Add" },
      ]}
      title={cloning ? "Clone device" : "Add device"}
      subtitle={
        seen && seen.state !== "hidden"
          ? `${seen.label}, seen on ${seen.seen_by?.label ?? seen.device.name} ${seen.port_name}.`
          : start
            ? startedFrom(start)
            : cloning
              ? "Pre-filled from an existing device - give it a new name, serial, and rack placement."
              : "A physical device - its type, site, and status."
      }
    >
      {neighbour && neighborQ.isError ? (
        <QueryError error={neighborQ.error} />
      ) : startQ.isError ? (
        <QueryError error={startQ.error} />
      ) : (neighbour && !seen) || (address && !start) ? (
        <Loading />
      ) : seen && !seen.prefill ? (
        <EmptyState title="This neighbour is documented already.">
          <Link to="/neighbours" className="link">
            Neighbours
          </Link>
        </EmptyState>
      ) : cloning && cloneQ.isLoading ? (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Spinner className="size-4" /> Loading source device…
        </div>
      ) : (
        <DeviceForm
          neighbor={
            seen?.prefill ? { ...seen, prefill: seen.prefill } : undefined
          }
          addressId={start?.id}
          initial={
            start
              ? { name: start.name, siteId: start.site_id ?? undefined }
              : rack || device_type || site || cabinet || profile
                ? {
                    rackId: rack,
                    position,
                    face,
                    mount,
                    deviceTypeId: device_type,
                    siteId: site,
                    cabinetId: cabinet,
                    dinRailId: din_rail,
                    dinOffset: din_offset,
                    profileIds: profile ? [profile] : undefined,
                  }
                : undefined
          }
          clone={cloning ? cloneQ.data?.initial : undefined}
          onSavedMany={() =>
            profile
              ? nav({
                  to: "/device-profiles/$id",
                  params: { id: profile },
                  search: { tab: "assigned" },
                })
              : nav({ to: "/devices" })
          }
          onSaved={(d, opts) => {
            if (opts?.place) {
              void nav({
                to: "/floorplans/$id",
                params: { id: opts.place.planId },
                search: { place: d.id, mounting: opts.place.mount },
              })
              return
            }
            if (opts?.send) {
              // Straight on to Send to site.
              nav({
                to: "/devices/$id",
                params: { id: d.id },
                search: { send: true },
              })
              return
            }
            nav({ to: "/devices/$id", params: { id: d.id } })
            if (neighbour || address) return
            // The moment ports are wanted is right after creating the box.
            toast("Give it ports?", {
              action: {
                label: "Add interfaces",
                onClick: () =>
                  nav({ to: "/interfaces/bulk", search: { device: d.id } }),
              },
            })
          }}
          onCancel={() =>
            address
              ? nav({ to: "/ips/$id", params: { id: address } })
              : nav({ to: neighbour ? "/neighbours" : "/devices" })
          }
        />
      )}
    </EditPageShell>
  )
}
