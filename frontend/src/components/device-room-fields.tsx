import { drawnWalls } from "@/lib/building-materials"
import { useMemo, useState } from "react"
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { toast } from "sonner"

import { ApiError, api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  Device,
  FloorPlan,
  FloorPlanContents,
  FloorPlanTile,
  FloorPlanTray,
  FloorTileMount,
  LocationPickerOption,
} from "@/lib/api"
import { objCan, useMe } from "@/lib/use-me"
import { Field, FormCombobox, useFieldErrors } from "@/components/forms"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { useWhyWrite } from "@/components/change-sets/write-gate"
import { floorPlanContentsKey } from "@/components/floorplan/use-floor-plan-data"
import { mountChange } from "@/components/floorplan/mount-change"
import { isMounted } from "@/components/floorplan/mounting"
import type { Mounting } from "@/components/floorplan/mounting"
import {
  MountButtons,
  MountingFields,
  nearestFirst,
} from "@/components/floorplan/mounting-fields"
import type { TrayChoice } from "@/components/floorplan/mounting-fields"
import {
  lineInArea,
  locationsAbove,
  locationsBelow,
  whereOnPlans,
} from "@/components/floorplan/tray-scope"
import type { WhereScope } from "@/components/floorplan/tray-scope"
import { useSiteRooms } from "@/components/room-field"

/** The mounting was refused: the fields show why, and nothing is saved. */
export class MountRefused extends Error {}

/** A floor of the site, as the picker lists them. */
interface PlanOption {
  id: string
  name: string
  stack_name: string | null
  kind?: string
  location_id: string | null
}

const planName = (p: { name: string; stack_name?: string | null }) =>
  p.stack_name && p.stack_name !== p.name
    ? `${p.stack_name} · ${p.name}`
    : p.name

/** The tiles a device stands on - one per plan it is placed on, only on the
 * plans the reader may view. */
export function useDevicePlacements(deviceId: string | undefined) {
  const { canDo } = useMe()
  return useQuery({
    queryKey: ["floor-tile-placement", "device", deviceId],
    queryFn: () =>
      apiAll<FloorPlanTile>(`/api/floor-plan-tiles/?device=${deviceId}`),
    enabled: !!deviceId && canDo("floorplan", "view"),
    // The page's "Show on floor plan" button asks the same as it opens.
    staleTime: 2_000,
  })
}

/**
 * The device form's **Room** tab: how the device is mounted where it stands
 * on a floor plan. That lives on the plan's tile, so this reads and writes
 * the tile, by the floor plan's own rules. On no plan yet, it picks the one
 * to place the device on once it is saved.
 */
export function useRoomMounting({
  device,
  siteId,
  suggested,
  wasIn,
  leaves,
  cantPlace,
}: {
  device?: Device
  siteId: string | null
  /** The mounting the device's role suggests. */
  suggested: FloorTileMount
  /** The rack or cabinet the device is in as saved. */
  wasIn: string | null
  /** A rack or cabinet is picked: saving takes the device off its plans. */
  leaves: string | null
  /** Why this form can't write a floor plan at all. */
  cantPlace: string | null
}) {
  const { canDo } = useMe()
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const placed = useDevicePlacements(device?.id)
  const tiles = useMemo(
    () => (placed.data?.results ?? []).filter((t) => t.floor_plan),
    [placed.data]
  )
  // Which of its plans the tab shows, and what was changed on each.
  const [shownId, setShownId] = useState<string | null>(null)
  const [drafts, setDrafts] = useState<Record<string, Partial<FloorPlanTile>>>(
    {}
  )
  // Not placed: the plan to place it on, and how; null follows the role.
  const [planId, setPlanId] = useState<string | null>(null)
  const [mount, setMount] = useState<FloorTileMount | null>(null)

  const plan = useQuery({
    queryKey: ["floor-plan", planId],
    queryFn: () => api<FloorPlan>(`/api/floor-plans/${planId}/`),
    enabled: !!planId,
  })
  const planRefused = !!plan.data && !objCan(plan.data, "change", true)

  const shown = tiles.find((t) => t.id === shownId) ?? tiles.at(0)
  // Planning to place it matters only while it stands nowhere.
  const placeOn =
    !tiles.length && !leaves && !cantPlace && !planRefused ? planId : null

  const commit = async () => {
    if (leaves) return
    for (const t of tiles) {
      const draft = drafts[t.id] as Partial<FloorPlanTile> | undefined
      if (!draft || !t.floor_plan) continue
      const { mount_tray, ...fields } = draft
      delete fields.height_above_floor_mm
      const contents = qc.getQueryData<FloorPlanContents>(
        floorPlanContentsKey(t.floor_plan.id)
      )
      const row = contents?.tiles.find((x) => x.id === t.id) ?? t
      try {
        await api(`/api/floor-plans/${t.floor_plan.id}/bulk/`, {
          method: "POST",
          body: JSON.stringify({
            tiles: {
              update: [
                {
                  id: t.id,
                  version: row.updated_at,
                  ...fields,
                  ...(mount_tray !== undefined
                    ? { mount_tray_id: mount_tray }
                    : {}),
                },
              ],
            },
          }),
        })
      } catch (err) {
        setShownId(t.id)
        // Somebody else changed it: read it again, the next save goes on top.
        if (err instanceof ApiError && err.status === 409)
          void qc.invalidateQueries({
            queryKey: floorPlanContentsKey(t.floor_plan.id),
          })
        throw new MountRefused(handleApiError(err) ?? "Couldn't save.")
      }
      setDrafts(({ [t.id]: _, ...rest }) => rest)
      void qc.invalidateQueries({
        queryKey: floorPlanContentsKey(t.floor_plan.id),
      })
      void qc.invalidateQueries({
        queryKey: ["floor-tile-placement", "device", device?.id],
      })
    }
  }

  return {
    device,
    siteId,
    wasIn,
    leaves,
    cantPlace,
    canView: canDo("floorplan", "view"),
    canChange: canDo("floorplan", "change"),
    query: placed,
    tiles,
    shown,
    setShownId,
    drafts,
    setDrafts,
    planId,
    setPlanId,
    planRefused,
    mount: mount ?? suggested,
    setMount,
    /** What the form's draft keeps. */
    picks: { planId, mount, drafts },
    setPicks: (v: {
      planId: string | null
      mount: FloorTileMount | null
      drafts: Record<string, Partial<FloorPlanTile>>
    }) => {
      setPlanId(v.planId)
      setMount(v.mount)
      setDrafts(v.drafts)
    },
    placed: tiles.length > 0,
    /** The plan the save goes on to, to place the device there. */
    placeOn,
    errors: fieldErrors,
    commit: async () => {
      reset()
      await commit()
    },
  }
}

export type RoomMounting = ReturnType<typeof useRoomMounting>

/** The room and location picked on the form, as the plans are matched with
 * them. */
function useWhere(
  siteId: string | null,
  locationId: string | null,
  roomId: string | null,
  locations: readonly LocationPickerOption[]
): WhereScope {
  const rooms = useSiteRooms(locationId || roomId ? siteId : null)
  return useMemo(() => {
    const all = rooms.data?.results ?? []
    const locationIds = locationsBelow(locationId, locations)
    return {
      room: all.find((r) => r.id === roomId) ?? null,
      location: locations.find((l) => l.id === locationId) ?? null,
      locationIds,
      aboveIds: locationsAbove(locationId, locations),
      roomIds: new Set(
        all.filter((r) => locationIds.has(r.location_id)).map((r) => r.id)
      ),
    }
  }, [rooms.data, locations, locationId, roomId])
}

export function DeviceRoomFields({
  room,
  siteName,
  locationId,
  roomId,
  locations,
  onPickPlan,
}: {
  room: RoomMounting
  siteName?: string
  /** What the form says: only trays of there are offered. */
  locationId: string | null
  roomId: string | null
  /** The site's locations. */
  locations: readonly LocationPickerOption[]
  /** A plan is picked: it is in no rack or cabinet any more. */
  onPickPlan: (id: string | null) => void
}) {
  const where = useWhere(room.siteId, locationId, roomId, locations)
  if (!room.canView) return <Line>You may not view floor plans.</Line>
  if (room.device && room.query.isError)
    return <QueryError error={room.query.error} />
  if (room.device && room.query.isLoading) return <Loading />
  if (room.shown)
    return <PlacedFields room={room} tile={room.shown} where={where} />
  return (
    <PlaceFields
      room={room}
      siteName={siteName}
      where={where}
      onPickPlan={onPickPlan}
    />
  )
}

/** One plan the device is on: its tile as this form has it, and its trays,
 * the nearest first. */
interface PlacedOn {
  tile: FloorPlanTile
  plan: FloorPlan
  contents: FloorPlanContents
  trays: (FloorPlanTray & TrayChoice)[]
}

function placedOn(
  loaded: Omit<PlacedOn, "trays">[],
  drafts: RoomMounting["drafts"],
  where: WhereScope
): PlacedOn[] {
  const scope = whereOnPlans(
    where,
    loaded.map(({ plan, contents }) => ({
      locationId: plan.location?.id ?? null,
      areas: contents.areas,
    }))
  )
  return loaded.map(({ tile, plan, contents }, i) => {
    const saved = contents.tiles.find((t) => t.id === tile.id) ?? tile
    const now = { ...saved, ...drafts[tile.id] }
    const part = scope?.parts[i] ?? "all"
    return {
      tile: now,
      plan,
      contents,
      trays: nearestFirst(contents.trays, [
        now.x + now.width / 2,
        now.y + now.height / 2,
      ]).map((t) => ({
        ...t,
        plan:
          loaded.length > 1
            ? planName({ name: plan.name, stack_name: plan.stack?.name })
            : undefined,
        outside:
          part === "all" || part.some((a) => lineInArea(t.points, a))
            ? undefined
            : scope?.name,
      })),
    }
  })
}

/** The plan it is on, and its mounting there. */
function PlacedFields({
  room,
  tile,
  where,
}: {
  room: RoomMounting
  tile: FloorPlanTile
  where: WhereScope
}) {
  const planId = tile.floor_plan!.id
  // All its plans: the trays of each are offered.
  const plans = useQueries({
    queries: room.tiles.map(({ floor_plan }) => ({
      queryKey: ["floor-plan", floor_plan!.id],
      queryFn: () => api<FloorPlan>(`/api/floor-plans/${floor_plan!.id}/`),
    })),
  })
  const rows = useQueries({
    queries: room.tiles.map(({ floor_plan }) => ({
      queryKey: floorPlanContentsKey(floor_plan!.id),
      queryFn: () =>
        api<FloorPlanContents>(`/api/floor-plans/${floor_plan!.id}/contents/`),
    })),
  })
  const at = room.tiles.findIndex((t) => t.id === tile.id)
  const plan = plans[at]
  const contents = rows[at]
  const inSet = useWhyWrite("POST /api/floor-plans/{}/bulk/")
  const err = plan.error ?? contents.error
  if (err) return <QueryError error={err} />
  if (!plan.data || !contents.data) return <Loading />
  const { trays, raised_floors } = contents.data
  const all = placedOn(
    room.tiles.flatMap((t, i) => {
      const [p, c] = [plans[i].data, rows[i].data]
      return p && c ? [{ tile: t, plan: p, contents: c }] : []
    }),
    room.drafts,
    where
  )
  const here = all.find((p) => p.tile.id === tile.id)!
  // On a plan that can't be changed no tray can be picked.
  const others = all.filter(
    (p) => p !== here && objCan(p.plan, "change", room.canChange)
  )
  const why = room.leaves
    ? `Saving puts it in ${room.leaves} and takes it off this plan.`
    : (room.cantPlace ??
      inSet ??
      (objCan(plan.data, "change", room.canChange)
        ? null
        : "You may not change this floor plan."))
  const change = (_ids: string[], c: Mounting) => {
    // A tray of another of its plans: mounted there, on that plan's tile.
    const other = others.find((o) => o.trays.some((t) => t.id === c.mount_tray))
    const on = other ?? here
    if (other) {
      room.setShownId(other.tile.id)
      if (other.tile.mount !== "tray") c = { mount: "tray", ...c }
    }
    // Tray without saying which: the nearest one of the room.
    const inside = on.trays.filter((t) => !t.outside)
    const offered = c.mount === "tray" && !c.mount_tray && inside.length
    const patch = mountChange(on.tile, c, {
      plan: on.plan,
      trays: offered ? inside : on.contents.trays,
      walls: drawnWalls(on.contents.walls, on.plan),
      tiles: on.contents.tiles,
    })
    if (patch === "blocked")
      toast.error("Another tile stands on the floor there.")
    else if (patch)
      room.setDrafts((d) => ({
        ...d,
        [on.tile.id]: { ...d[on.tile.id], ...patch },
      }))
  }
  return (
    <>
      {room.tiles.length > 1 ? (
        <FormCombobox
          label="Floor plan"
          value={tile.id}
          onChange={(v) => v && room.setShownId(v)}
          options={room.tiles.map((t) => ({
            value: t.id,
            label: planName(t.floor_plan!),
          }))}
          searchPlaceholder="Search floor plans…"
          emptyText="No floor plans."
        />
      ) : null}
      <Field label={room.tiles.length > 1 ? "Placed on" : "Floor plan"}>
        <p className="flex h-8 items-center text-sm">
          <Link
            to="/floorplans/$id"
            params={{ id: planId }}
            search={{ tile: tile.id }}
            className="link"
          >
            {planName({
              name: plan.data.name,
              stack_name: plan.data.stack?.name,
            })}
          </Link>
        </p>
      </Field>
      <MountingFields
        tiles={[here.tile]}
        target={{
          ceilingMm: plan.data.ceiling_mm,
          trays,
          areas: raised_floors,
        }}
        onChange={change}
        trayChoices={[here, ...others].flatMap((p) => p.trays)}
        errors={room.errors}
        disabled={!!why}
      />
      {why && <Line>{why}</Line>}
    </>
  )
}

/** On no plan: which one to place it on, and how it is mounted there. */
function PlaceFields({
  room,
  siteName,
  where,
  onPickPlan,
}: {
  room: RoomMounting
  siteName?: string
  where: WhereScope
  onPickPlan: (id: string | null) => void
}) {
  const { canDo } = useMe()
  const inSet = useWhyWrite("POST /api/floor-plans/{}/bulk/")
  const { siteId, planId, planRefused } = room
  const why =
    room.cantPlace ??
    inSet ??
    (room.canChange ? null : "You may not change floor plans.")
  const plans = useQuery({
    queryKey: ["floor-plans-picker", siteId],
    queryFn: () =>
      apiAll<PlanOption>(`/api/floor-plans/?picker=1&site=${siteId}`),
    enabled: !!siteId && !why,
  })
  const trays = useQuery({
    queryKey: ["floor-plan-trays", planId],
    queryFn: () =>
      apiAll<FloorPlanTray>(`/api/floor-plan-trays/?floor_plan=${planId}`),
    enabled: !!planId,
  })
  if (why) return <Line>It is on no floor plan. {why}</Line>
  if (!siteId) return <Line>Pick a site first.</Line>
  if (plans.isError) return <QueryError error={plans.error} />
  if (!plans.data) return <Loading />
  // A live view shows another plan: place it on that one.
  const options = plans.data.results.filter((p) => p.kind !== "view")
  // Plans of the location picked come first.
  const near = options.filter(
    (p) => p.location_id && where.locationIds.has(p.location_id)
  )
  const far = options.filter((p) => !near.includes(p))
  if (!options.length)
    return (
      <Line>
        {siteName ?? "The site"} has no floor plan.{" "}
        {canDo("floorplan", "add") && (
          <Link
            to="/floorplans/new"
            search={{ site: siteId }}
            className="link whitespace-nowrap"
          >
            Add floor plan
          </Link>
        )}
      </Line>
    )
  return (
    <>
      <FormCombobox
        label="Floor plan"
        hint="optional"
        value={planId}
        onChange={onPickPlan}
        noneLabel="Not on a floor plan"
        options={[...near, ...far].map((p) => ({
          value: p.id,
          label: planName(p),
          group: !near.length
            ? undefined
            : near.includes(p)
              ? where.location?.name
              : `Others in ${siteName ?? "the site"}`,
        }))}
        placeholder="Select a floor plan…"
        searchPlaceholder="Search floor plans…"
        emptyText="No floor plans."
        error={planRefused ? "You may not change this floor plan." : undefined}
      />
      {planId && !planRefused && (
        <MountButtons
          value={room.mount}
          onChange={room.setMount}
          noTray={
            !(trays.data?.results ?? []).some((t) => t.level !== "underfloor")
          }
        />
      )}
      {planId && !planRefused && room.wasIn && (
        <Line>Saving takes it out of {room.wasIn}.</Line>
      )}
    </>
  )
}

function Line({ children }: { children: React.ReactNode }) {
  return <p className="text-sm text-muted-foreground">{children}</p>
}

/** "Ceiling, 3400 mm" or "Tray OH-1, 3100 mm": how a tile is mounted. */
export function mountText(
  tile: Pick<FloorPlanTile, "mount" | "height_above_floor_mm">,
  trayName?: string
): string {
  if (!isMounted(tile)) return "Floor"
  const on =
    tile.mount === "tray"
      ? ["Tray", trayName].filter(Boolean).join(" ")
      : tile.mount === "wall"
        ? "Wall"
        : "Ceiling"
  return tile.height_above_floor_mm != null
    ? `${on}, ${tile.height_above_floor_mm} mm`
    : on
}

/** Where a device stands in the room, as its page shows it: the floor plan
 * and the mounting there. */
export function roomRows(tiles: readonly FloorPlanTile[]): KvRow[] {
  return tiles.flatMap((t) =>
    t.floor_plan
      ? [
          {
            label: "Floor plan",
            value: (
              <Link
                to="/floorplans/$id"
                params={{ id: t.floor_plan.id }}
                search={{ tile: t.id }}
                className="link"
              >
                {planName(t.floor_plan)}
              </Link>
            ),
          },
          { label: "Mounting", value: <MountingCell tile={t} /> },
        ]
      : []
  )
}

function MountingCell({ tile }: { tile: FloorPlanTile }) {
  const planId = tile.floor_plan!.id
  const trays = useQuery({
    queryKey: ["floor-plan-trays", planId],
    queryFn: () =>
      apiAll<FloorPlanTray>(`/api/floor-plan-trays/?floor_plan=${planId}`),
    enabled: tile.mount === "tray",
  })
  const tray = trays.data?.results.find((t) => t.id === tile.mount_tray)
  return <span className="num">{mountText(tile, tray?.name)}</span>
}
