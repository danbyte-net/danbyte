import { useContext, useEffect, useMemo } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Cabinet, CabinetCablesPayload, Device } from "@/lib/api"
import { useCableWaysMode } from "@/lib/cable-ways-pref"
import { useCablesOff } from "@/lib/cables-off"
import { cordLead } from "@/lib/cord-run"
import type { CordEnd } from "@/lib/cord-run"
import { findPortMarker } from "@/lib/faceplate-geometry"
import { fittedSize, portLocal } from "@/lib/model-ports"
import type { ModelPortsDoc } from "@/lib/model-ports"
import type { PlateBox } from "@/lib/photo-calibration"
import { fibreColor, fibreGrade } from "@/lib/fibre-colours"
import {
  calibratedPhotos,
  frontPhoto,
  usePhotoAspects,
} from "@/components/cabinet-devices"

import {
  dinModelPose,
  dinModelTargetM,
  placeDevices,
  platePointM,
} from "./cabinet-geometry"
import type { CabinetBoxM, PlacedDevice, PlateFrameM } from "./cabinet-geometry"
import { frontMarkers } from "./cabinet-markers"
import type { TypeFacts } from "./cabinet-markers"
import { cabinetEntries, entryOnPlate, layCabinet } from "./cabinet-lay"
import type { CabinetEntry, CabinetWay, LayEnd, P3 } from "./cabinet-lay"
import { useCordVersion } from "./cable-trace-3d"
import { MergedCables } from "./cable-tubes-3d"
import type { CableTube } from "./cable-tubes-3d"
import { CableWaysContext, useWaySelected } from "./cable-ways-3d"
import { useCordEnds } from "./cord-ends"
import { GHOST_OPACITY } from "./port-plugs"
import { rackToWorld } from "./rack-models"
import { useTracedCables } from "./trace-store"
import { BEND_BY_DIA, layDiameterM, mediumOf } from "./tray-lay"
import { modelScale } from "./world"
import type { SceneModel } from "./world"

/** The others while a cable is traced. */
const DIM = 0.15
const NO_CABLES: CabinetCablesPayload["cables"] = []

/** The cables at the devices of a cabinet. */
export function useCabinetCables(cabinetId: string, enabled = true) {
  return useQuery({
    queryKey: ["cabinet-cables", cabinetId],
    queryFn: () =>
      api<CabinetCablesPayload>(`/api/cabinets/${cabinetId}/cables/`),
    staleTime: 30_000,
    enabled,
  })
}

/** What says where a device's ports are. */
interface PortFacts {
  model: SceneModel | undefined
  ports: ModelPortsDoc | undefined
  facts: TypeFacts | null
  aspects: ReadonlyMap<string, number>
}

/** A port on a device's front, on the plate (mm): on its 3D model, at its
 * marker on the photo, or - not marked - near the lower edge, the `index`-th
 * of `count` such ones from the left. */
export function portOnPlate(
  p: PlacedDevice,
  port: string,
  frame: PlateFrameM,
  { model, ports, facts, aspects }: PortFacts,
  [index, count]: readonly [number, number] = [0, 1]
): { at: P3; lead?: P3; marked: boolean } {
  const { device: d, body, box } = p
  const position = d.vc_position ?? null
  const mapped =
    model && ports ? findPortMarker(ports.ports, port, position) : undefined
  if (model && ports && mapped) {
    const size = fittedSize(
      ports.bounds,
      modelScale(ports.bounds, dinModelTargetM(body, facts?.depth), model.fit)
    )
    const pose = dinModelPose(box, size)
    const local = portLocal(mapped.p, size)
    const at = local.map((v, i) => v + pose.position[i]) as P3
    const lead = at.map((v, i) => v + mapped.n[i] * LEAD_M) as P3
    return {
      at: onPlate(frame, at),
      lead: onPlate(frame, lead),
      marked: true,
    }
  }
  const front = (frame.front - (box.center[2] - box.size[2] / 2)) * 1000
  const marker = findPortMarker(frontMarkers(d, facts?.ports), port, position)
  if (marker) {
    const photo: PlateBox =
      (d.device_type?.front_image
        ? frontPhoto(d, p.rail, body, aspects)?.box
        : null) ?? body
    const within = (v: number, a: number, size: number) =>
      Math.max(a, Math.min(v, a + size))
    return {
      at: [
        within(photo.x + marker.x * photo.width, body.x, body.width),
        within(photo.y + marker.y * photo.height, body.y, body.height),
        front,
      ],
      marked: true,
    }
  }
  return {
    at: [
      body.x + (body.width * (index + 1)) / (count + 1),
      body.y + body.height * 0.85,
      front,
    ],
    marked: false,
  }
}

/** How far a lead comes out of a port on a model. */
const LEAD_M = 0.014

/** A point of the cabinet's frame (m) on the plate (mm). */
const onPlate = (frame: PlateFrameM, [x, y, z]: P3): P3 => [
  (frame.left - x) * 1000,
  (frame.top - y) * 1000,
  (frame.front - z) * 1000,
]
/** And back. */
const offPlate = (frame: PlateFrameM, [x, y, f]: P3): P3 => [
  ...platePointM(frame, x, y),
  frame.front - f / 1000,
]

/** One stretch of a cable in the cabinet: `rank` as the trace orders them. */
interface Stretch {
  id: string
  cable: CabinetCablesPayload["cables"][number]
  a: CabinetCablesPayload["cables"][number]["ends"][number] | null
  b: CabinetCablesPayload["cables"][number]["ends"][number] | null
  rank: number
}

/** What is drawn of each cable: from port to port in the cabinet, or from a
 * port to where it leaves. */
export function stretchesOf(
  cables: CabinetCablesPayload["cables"],
  drawn: (deviceId: string) => boolean
): Stretch[] {
  return cables.flatMap((cable): Stretch[] => {
    const here = (end: "A" | "B") =>
      cable.ends.filter(
        (e) => e.end === end && e.inside && e.device && drawn(e.device)
      )
    const [a, b] = [here("A"), here("B")]
    const within = cable.ends.some((e) => e.end === "A" && e.inside)
      ? cable.ends.some((e) => e.end === "B" && e.inside)
      : false
    if (a.length && b.length)
      return Array.from({ length: Math.max(a.length, b.length) }, (_, i) => ({
        id: `${cable.id}|${i}`,
        cable,
        a: a[Math.min(i, a.length - 1)],
        b: b[Math.min(i, b.length - 1)],
        rank: 1,
      }))
    // Its other end is in here too, but has no place on a rail.
    if (within) return []
    return [
      ...a.map((e, i) => ({
        id: `${cable.id}|A${i}`,
        cable,
        a: e,
        b: null,
        rank: 0,
      })),
      ...b.map((e, i) => ({
        id: `${cable.id}|B${i}`,
        cable,
        a: null,
        b: e,
        rank: 2,
      })),
    ]
  })
}

/**
 * The cables in an open cabinet, each from its port through the wiring ducts
 * (cabinet-lay) to the other port, or to the hole it leaves by. In a room
 * `entries` says where each comes in, so that it meets the room's run.
 *
 * Drawn in world coordinates, as `MergedCables` measures in them: this
 * undoes the turn and place of the cabinet it stands in.
 */
export function CabinetCables({
  cabinet,
  box,
  frame,
  devices,
  factsOf,
  models,
  centre,
  rotY,
  entries,
  xray = false,
}: {
  cabinet: Cabinet
  box: CabinetBoxM
  frame: PlateFrameM
  devices: Device[]
  factsOf: (typeId: string | undefined) => TypeFacts | null
  models: Readonly<Record<string, SceneModel>>
  centre: readonly [number, number]
  rotY: number
  entries?: ReadonlyMap<string, CabinetEntry>
  xray?: boolean
}) {
  const ctx = useContext(CableWaysContext)
  const mode = useCableWaysMode()
  const hide = useCablesOff() || mode === "hide"
  const traced = useTracedCables(ctx?.trace)
  const selected = useWaySelected()
  const cords = useCordEnds()
  const version = useCordVersion(cords)
  const query = useCabinetCables(cabinet.id)
  const cables = query.data?.cables ?? NO_CABLES
  const modelPorts = query.data?.model_ports
  const aspects = usePhotoAspects(
    useMemo(() => calibratedPhotos(devices), [devices])
  )
  const placed = useMemo(
    () =>
      placeDevices(
        frame,
        cabinet.rails,
        devices,
        (id) => factsOf(id)?.depth ?? null
      ),
    [frame, cabinet.rails, devices, factsOf]
  )

  const drawn = useMemo(() => {
    // Stands for what `cords` holds.
    void version
    const byId = new Map(placed.map((p) => [p.device.id, p]))
    const stretches = stretchesOf(cables, (id) => byId.has(id))
    const plate = {
      width: cabinet.inner_width_mm,
      height: cabinet.inner_height_mm,
    }
    const local = (p: P3): P3 => {
      const [dx, dz] = [p[0] - centre[0], p[2] - centre[1]]
      const [c, s] = [Math.cos(rotY), Math.sin(rotY)]
      return [dx * c - dz * s, p[1], dx * s + dz * c]
    }
    // The ports with no marker stand beside each other.
    const loose = new Map<string, string[]>()
    const portOf = (
      e: NonNullable<Stretch["a"]>,
      spot: readonly [number, number]
    ) => {
      const p = byId.get(e.device!)!
      return portOnPlate(
        p,
        e.port,
        frame,
        {
          model: models[p.device.id],
          ports: modelPorts?.[p.device.id],
          facts: factsOf(p.device.device_type?.id),
          aspects,
        },
        spot
      )
    }
    for (const s of stretches)
      for (const e of [s.a, s.b]) {
        if (!e || portOf(e, [0, 1]).marked) continue
        const list = loose.get(e.device!) ?? []
        if (!list.includes(e.port)) list.push(e.port)
        loose.set(e.device!, list)
      }
    for (const list of loose.values())
      list.sort((x, y) => x.localeCompare(y, undefined, { numeric: true }))
    const endOf = (e: NonNullable<Stretch["a"]>): LayEnd => {
      const p = byId.get(e.device!)!
      const list = loose.get(e.device!) ?? []
      const port = portOf(e, [list.indexOf(e.port), list.length])
      const cord: CordEnd | null = cords?.get(e.device!, e.port) ?? null
      const [at, lead] = cord
        ? cordLead(cord).map((q) => onPlate(frame, local(q)))
        : [port.at, port.lead]
      return { kind: "port", at, lead, body: p.body }
    }
    // Where they leave: as the room says, else the hole nearest to the port.
    const out = stretches.filter((s) => !s.a || !s.b)
    const own = cabinetEntries(
      cabinet.holes,
      box,
      out
        .filter((s) => !entries?.has(s.cable.id))
        .map((s) => ({
          id: s.id,
          dia: layDiameterM(s.cable.type, s.cable.outer_diameter_mm),
          toward: offPlate(frame, portOf((s.a ?? s.b)!, [0, 1]).at),
        }))
    )
    const ways = stretches.map((s): CabinetWay => {
      const entry = entries?.get(s.cable.id) ?? own.get(s.id)
      const leave = entry ? entryOnPlate(entry, box, plate) : null
      const dia = layDiameterM(s.cable.type, s.cable.outer_diameter_mm) * 1000
      return {
        id: s.id,
        dia,
        bend: s.cable.min_bend_mm ?? BEND_BY_DIA * dia,
        medium: mediumOf(s.cable.type),
        a: s.a ? endOf(s.a) : leave!,
        b: s.b ? endOf(s.b) : leave!,
      }
    })
    const laid = layCabinet(
      {
        ...plate,
        outer: {
          width: box.width * 1000,
          height: box.height * 1000,
          depth: box.depth * 1000,
        },
        rails: cabinet.rails,
        ducts: cabinet.ducts,
        bodies: placed.map((p) => p.body),
        front: Math.max(
          0,
          ...placed.map(
            (p) => (frame.front - p.box.center[2] + p.box.size[2] / 2) * 1000
          )
        ),
      },
      ways
    )
    return stretches.map((s, i) => {
      const radius = ways[i].dia / 2000
      const tube: CableTube = {
        cableId: s.cable.id,
        points: laid
          .get(s.id)!
          .map((p) => rackToWorld(centre, rotY, offPlate(frame, p))),
        color: fibreGrade(s.cable.type)
          ? fibreColor(s.cable.color, s.cable.type)
          : s.cable.color || "#64748b",
        radius,
        jacket: { radius, pitch: 0, count: 1 },
        startUp: null,
        endUp: null,
        apart: [0, 0],
      }
      return { ...s, tube }
    })
  }, [
    placed,
    cables,
    modelPorts,
    cabinet,
    box,
    frame,
    models,
    factsOf,
    aspects,
    cords,
    version,
    entries,
    centre,
    rotY,
  ])

  const trace = ctx?.trace
  useEffect(() => {
    if (!trace || !traced.size) return
    const keys = drawn.flatMap((s) => {
      if (!traced.has(s.cable.id)) return []
      const name = (e: Stretch["a"]) =>
        e ? `${e.device_name} · ${e.port}` : undefined
      // Ports look out of the front, the frame's −z.
      const face: [number, number] = [-Math.sin(rotY), -Math.cos(rotY)]
      const key = `cabinet:${cabinet.id}:${s.id}`
      trace.put({
        key,
        cableId: s.cable.id,
        points: s.tube.points,
        radius: s.tube.radius,
        rank: s.rank,
        aLabel: name(s.a),
        bLabel: name(s.b),
        aFace: s.a ? face : null,
        bFace: s.b ? face : null,
      })
      return [key]
    })
    return () => keys.forEach((k) => trace.drop(k))
  }, [trace, traced, drawn, cabinet.id, rotY])

  const hidden = useMemo(
    () => new Set([...traced, ...(selected ? [selected] : [])]),
    [traced, selected]
  )
  const tubes = useMemo(() => drawn.map((s) => s.tube), [drawn])
  if (hide || !tubes.length) return null
  return (
    <group rotation={[0, -rotY, 0]}>
      <group position={[-centre[0], 0, -centre[1]]}>
        <MergedCables
          tubes={tubes}
          hidden={hidden}
          xray={xray}
          dim={traced.size ? DIM : mode === "ghost" ? GHOST_OPACITY : null}
          order={xray ? 5 : 0}
          onSelect={(id) =>
            ctx?.onPick ? ctx.onPick(id) : ctx?.store.toggle(id)
          }
        />
      </group>
    </group>
  )
}
