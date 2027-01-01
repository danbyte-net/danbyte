import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react"
import { useQueryClient } from "@tanstack/react-query"
import type { ThreeEvent } from "@react-three/fiber"
import * as THREE from "three"

import {
  cordLead,
  jacketCount,
  roundCorners,
  runCable,
  sizedJacket,
} from "@/lib/cord-run"
import type { CordEnd, CordEndStore } from "@/lib/cord-run"
import { copperColor, fibreColor, fibreGrade } from "@/lib/fibre-colours"
import type { CableWaysMode } from "@/lib/cable-ways-pref"
import { isEnclosed } from "@/lib/rack-look"
import type { CableWayStore } from "@/lib/cable-way-store"

import { CableHoverCard } from "./cable-hover-card"
import { bendLimit, cordKind, LOOP_SPAN_M } from "./cable-loops"
import type { CordKind, LoopStore } from "./cable-loops"
import { FOLLOW_OPACITY, RackLoops } from "./cable-loops-3d"
import { CordFadeContext } from "./cord-fade"
import { modelsLoading } from "./device-model"
import { useEndsThere } from "./ends-there"
import { portLocal } from "./cable-trace-3d"
import { PLUG_REACH_M } from "./device-model-port-markers"
import { GHOST_OPACITY } from "./port-plugs"
import { PLUG_RENDER_ORDER } from "./plug-overlay"
import type { TracePart } from "./trace-path"
import { useTracedCables } from "./trace-store"
import type { TraceStore } from "./trace-store"
import {
  bundles,
  dressAnchor,
  fanPlaces,
  isManager,
  PLUG_DEFAULT_M,
  pathwayFills,
  portRowsM,
  rackFrameM,
  rackLanes,
  rackLocal,
  wayDiameterMm,
  wayLod,
  wayRun,
} from "./way-geometry"
import type {
  EntryGeo,
  ManagerGeo,
  PortAnchor,
  SceneCord,
  ScenePathway,
  SceneWay,
  Vec3,
  WayRun,
} from "./way-geometry"
import {
  deviceBoxM,
  rackFootprintM,
  rackOpeningM,
  syntheticPortMarkers,
  tileWorldPose,
} from "./world"
import { useLaidWays } from "./laid-ways"
import { facesToLay } from "./way-lay"
import type { LayFace, WayToLay } from "./way-lay"
import { CORD_SURFACE, cordMesh } from "./cord-mesh"
import type { CordMesh } from "./cord-mesh"
import { useRackCords, useSettledLoops } from "./settled-loops"
import type { RackCord } from "./settled-loops"
import type { SettleBounds } from "./loop-solve"
import type {
  ScenePayload,
  SceneDevice,
  SceneRack,
  SceneTile,
  Tier,
} from "./world"
import { useCableWaysMode } from "@/lib/cable-ways-pref"
import { useDrawnPluggables } from "@/lib/ports-outlined"

export interface CableWaysScene {
  store: CableWayStore
  onPick?: (cableId: string) => void
  /** The view's cords (port-plugs): a way starts at a drawn cord's lead. */
  cords?: CordEndStore | null
  /** End the tails of cords no way continues (the rack view: nothing else
   * draws their cables there). */
  tails?: boolean
  /** The view's traced cable (trace-highlight): the ways of its cables
   * are put there, and drawn by it. */
  trace?: TraceStore
  /** Draw near patch cords as hanging loops (Cable shape: Natural), and
   * keep them here for the picked cable's card and trace. */
  loops?: LoopStore | null
}

export const CableWaysContext = createContext<CableWaysScene | null>(null)

const noSubscribe = () => () => {}
const noVersion = () => 0

/** The cable drawn lit - picked, or at the selected port - re-rendering on
 * a change (null without a view). */
export function useWaySelected(): string | null {
  const s = useContext(CableWaysContext)?.store ?? null
  useSyncExternalStore(
    s?.subscribe ?? noSubscribe,
    s?.getVersion ?? noVersion,
    noVersion
  )
  return s?.lit ?? null
}

/** The selected port's cable while the ports come first. */
function useWayFollowed(): string | null {
  const s = useContext(CableWaysContext)?.store ?? null
  return useSyncExternalStore(
    s?.subscribe ?? noSubscribe,
    () => s?.followed ?? null,
    () => null
  )
}

/** A cable way's colour when its cable records none: the room's grey. */
export const WAY_CABLE_COLOR = "#64748b"
/** Drawn managers and entries without a kit: dark steel. */
const MANAGER_COLOR = "#3f3f46"
const BRUSH_COLOR = "#52525b"
/** Bends no tighter than this (m): a patch cord's, about 4 × its jacket. */
const WAY_BEND_M = 0.022
/** Around a cable up close; a bundle's tube. */
const RADIAL = 6
const LAID_RADIAL = 12
const BUNDLE_RADIAL = 10
/** Ghosted ways, and the rest while one is picked. */
const PICK_GHOST = 0.12

/** A run's cross-section from the cord at its start (else its far end):
 * a zip cord's or ribbon's jackets side by side, rack frame. */
export interface WayProfile {
  radius: number
  pitch: number
  count: number
  startUp: Vec3 | null
  endUp: Vec3 | null
}

interface Drawn {
  way: SceneWay
  run: WayRun
  dia: number
  color: string
  profile: WayProfile | null
  /** Which face of the rack each end's port is on, as the rack frame's z
   * (-1 front, 1 rear): the way's start, then its far end (AB). */
  faces: [number, number | null]
  /** Its line is laid through the rack's managers (way-lay), bends and all;
   * else a squared run. */
  laid?: boolean
}

/** The rack face (-1 front, 1 rear, rack frame) an end's port is on: the
 * way its lead leaves the port, else the panel it was found on. */
function endFace(e: WayEndRaw): number {
  const dz = e.stub[2] - e.p[2]
  return Math.abs(dz) > 1e-4 ? Math.sign(dz) : e.rear ? 1 : -1
}

/** A way's end as it is drawn, before dressing: the port (a drawn cord's
 * `cable` exit where there is one, else the port's own anchor), its stub's
 * way out, how far a plug reaches past `p`, and the cord. */
export interface WayEndRaw {
  p: Vec3
  stub: Vec3
  plugM: number
  rear: boolean
  dev: SceneDevice
  cord: CordEnd | null
}

/**
 * Where a way's end starts: at its port's drawn cord - the exit of the
 * plug's tail, along its +Z - or, published while the pluggables are
 * hidden, the port's own anchor (both from the device's model, so never a
 * neighbour's jack). Without one, the port's photo marker (cable-trace
 * portLocal); a modelled device's port no marker places would land mid-
 * panel, so up close it waits for its model's (null) - from afar, where
 * the ways are bundles and no plug is drawn, the panel will do
 * (`approx`). `toLocal` turns the view's frame into the rack's.
 */
export function wayEndRaw(
  rack: SceneRack,
  dev: SceneDevice,
  port: string,
  cord: CordEnd | null,
  toLocal: ((p: Vec3) => Vec3) | undefined,
  approx = false
): WayEndRaw | null {
  const at = portLocal(rack, dev, port)
  if (cord && toLocal) {
    const [p, lead] = cordLead(cord)
    return {
      p: toLocal(p),
      stub: toLocal(lead),
      // A drawn cord's exit is already past its plug.
      plugM: cord.bare ? PLUG_DEFAULT_M : 0,
      rear: at?.rear ?? false,
      dev,
      cord: cord.bare ? null : cord,
    }
  }
  if (!at) return null
  // A strip's outlet keeps its own stub to the rail lane.
  if (at.strip)
    return { p: at.p, stub: at.stub, plugM: -1, rear: at.rear, dev, cord: null }
  if (dev.model && !at.anchored && !approx) return null
  return {
    p: at.p,
    stub: at.stub,
    plugM: dev.model ? PLUG_REACH_M : PLUG_DEFAULT_M,
    rear: at.rear,
    dev,
    cord: null,
  }
}

/** How long a cord's tail runs on past its exit while it tapers shut (m). */
export const TAIL_TAPER_M = 0.008
const TAPER = [
  [0, 1],
  [0.35, 0.92],
  [0.7, 0.62],
  [1, 0.15],
] as const

/**
 * The tapers that end the tails of a rack's drawn cords no way continues
 * (rack frame): per jacket, out of the `cable` exit along its +Z, the
 * jacket's radius closing to a point - so a tail ends, not cut off. `used`
 * holds the `device|port` of each drawn way's ends.
 */
export function tailTapers(
  rack: Pick<SceneRack, "devices">,
  cords: Pick<CordEndStore, "device">,
  used: ReadonlySet<string>,
  toLocal: (p: Vec3) => Vec3
): { points: Vec3[]; radii: number[]; color: string }[] {
  const out: { points: Vec3[]; radii: number[]; color: string }[] = []
  for (const dev of rack.devices) {
    const ends = cords.device(dev.id)
    if (!ends) continue
    for (const [port, e] of ends) {
      if (e.bare || used.has(`${dev.id}|${port}`)) continue
      const k = e.scale / 1000
      const r = ((e.cable?.jacket_mm ?? 3) / 2) * k
      const count = jacketCount(e.cable)
      const pitch = (e.cable?.pitch_mm ?? e.cable?.jacket_mm ?? 3) * k
      const offs = Array.from(
        { length: count },
        (_, i) => (i - (count - 1) / 2) * pitch
      )
      for (const o of offs) {
        const base: Vec3 = [
          e.at[0] + e.x[0] * o,
          e.at[1] + e.x[1] * o,
          e.at[2] + e.x[2] * o,
        ]
        out.push({
          points: TAPER.map(([t]) =>
            toLocal([
              base[0] + e.z[0] * TAIL_TAPER_M * t,
              base[1] + e.z[1] * TAIL_TAPER_M * t,
              base[2] + e.z[2] * TAIL_TAPER_M * t,
            ])
          ),
          radii: TAPER.map(([, f]) => r * f),
          color: e.color ?? WAY_CABLE_COLOR,
        })
      }
    }
  }
  return out
}

/** A direction in the view's frame turned into the rack's. */
function dirLocal(toLocal: (p: Vec3) => Vec3, at: Vec3, d: Vec3): Vec3 {
  const a = toLocal(at)
  const b = toLocal([at[0] + d[0], at[1] + d[1], at[2] + d[2]])
  return [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
}

/** A way's cross-section from its ends' cords (null without one: the
 * way's own tube at the cable's diameter). */
export function wayProfile(
  a: CordEnd | null,
  b: CordEnd | null,
  toLocal: ((p: Vec3) => Vec3) | undefined,
  outer?: number | null
): WayProfile | null {
  const c = runCable(a, b, outer)
  if (!c || !toLocal) return null
  const count = jacketCount(c.cable)
  const k = c.scale / 1000
  return {
    radius: (c.cable.jacket_mm / 2) * k,
    pitch: (c.cable.pitch_mm ?? c.cable.jacket_mm) * k,
    count,
    startUp: a ? dirLocal(toLocal, a.at, a.y) : null,
    endUp: b ? dirLocal(toLocal, b.at, b.y) : null,
  }
}

/** A way's colour: with a cord drawn, the cord's jacket (so the run
 * continues its tail); else the cable's, else the room's grey. */
export function wayColor(
  way: Pick<SceneWay, "color" | "type">,
  cord: CordEnd | null
): string {
  if (cord?.color) return cord.color
  if (cord)
    return fibreGrade(way.type)
      ? fibreColor(way.color, way.type)
      : copperColor(way.color)
  return way.color || WAY_CABLE_COLOR
}

/**
 * One rack's cable ways, in the rack group's frame (rack-mesh): each
 * stored way drawn along its pathways - recorded ones solid, proposed ones
 * see-through (never counted until accepted) - every cable of the rack in
 * one merged mesh up close, one bundle per manager further off
 * (`wayLod`). Ghost draws them all see-through; Hide draws none. Its
 * managers and entries are drawn here when the rack has no kit model to
 * draw them (rack-kit does), and coloured by `fill` (indicative).
 * Nothing runs per frame: the geometry is built when the ways, the cords
 * at their ports or the choices change.
 */
export function RackCableWays({
  rack,
  tier,
  mode,
  fill,
  kitDrawn,
  toLocal,
  selectedDevice = null,
}: {
  rack: SceneRack
  tier: Tier
  mode: CableWaysMode
  fill: boolean
  /** The rack's kit model draws its own managers and entries. */
  kitDrawn: boolean
  /** World → this rack's frame, for the cords' leads (the room's). */
  toLocal?: (p: Vec3) => Vec3
  /** The device picked in this rack: the cords in front of it fade. */
  selectedDevice?: string | null
}) {
  const ctx = useContext(CableWaysContext)
  const cords = ctx?.cords ?? null
  // This rack's cords only: a room's other racks publish theirs too.
  const cordRevs = () =>
    cords ? rack.devices.map((d) => cords.rev(d.id)).join() : ""
  const cordVersion = useSyncExternalStore(
    cords?.subscribe ?? noSubscribe,
    cordRevs,
    cordRevs
  )
  // The list of plugs comes first, then their models.
  const queries = useQueryClient()
  const plugsLoading = useCallback(
    () =>
      queries.isFetching({ queryKey: ["device-leds"] }) > 0 || modelsLoading(),
    [queries]
  )
  const selected = useWaySelected()
  const followed = useWayFollowed()
  const fade = useContext(CordFadeContext)
  const portsFirst = useDrawnPluggables() === "ghost"
  const { depthM: depth } = rackFrameM(rack)
  const pathways = useMemo(
    () => new Map((rack.pathways ?? []).map((p) => [p.key, p])),
    [rack.pathways]
  )
  const ways = rack.ways ?? NO_WAYS
  const lanes = useMemo(() => rackLanes(pathways, ways), [pathways, ways])
  const lod = wayLod(tier)
  const loopStore = ctx?.loops ?? null
  const looped = loopStore != null && lod === "cables" && mode !== "hide"
  // The rack's own view has the cables between its ports with the rack; a
  // room asks for them, and draws its runs until the loops are there.
  const room = !rack.cords
  const patches = useRackCords(rack, looped)
  // Laid once their plugs are there: they would jump when one comes later.
  const ports = useMemo(() => {
    const here = new Set(rack.devices.map((d) => d.id))
    return [...patches, ...ways].flatMap((c) =>
      c.ends.flatMap((e) =>
        here.has(e.device) ? [`${e.device}|${e.port}`] : []
      )
    )
  }, [rack.devices, patches, ways])
  const ready = useEndsThere(
    ports,
    cords,
    cordVersion,
    lod === "cables" && mode !== "hide",
    plugsLoading
  )
  const hanging = useMemo(
    () =>
      looped && ready && toLocal
        ? rackCords(rack, patches, cords, toLocal)
        : NO_CORDS,
    // `cordVersion` stands for what `cords` holds.
    [looped, ready, rack, patches, cords, cordVersion, toLocal]
  )
  const bounds = useMemo(() => loopBounds(rack), [rack])
  const loops = useSettledLoops(rack.id, hanging, bounds, loopStore)
  useEffect(() => {
    if (!loopStore) return
    loopStore.set(rack.id, new Map(loops.map((l) => [l.cableId, l])))
    return () => loopStore.set(rack.id, new Map())
  }, [loopStore, rack.id, loops])
  useEffect(() => {
    if (tier === "far") loopStore?.forget(rack.id)
  }, [tier, loopStore, rack.id])
  const [squaredWays, toLay] = useMemo(() => {
    const lay: WayToLay[] = []
    const all = drawnWays({
      rack,
      pathways,
      lanes,
      cords,
      toLocal,
      approx: lod === "bundles",
      lay: looped ? lay : undefined,
      minBends: new Map(
        patches.flatMap((c) =>
          c.min_bend_mm ? [[c.cable_id, c.min_bend_mm]] : []
        )
      ),
    })
    return [all, lay]
    // `cordVersion` stands for what `cords` holds.
  }, [rack, pathways, lanes, cords, cordVersion, toLocal, lod, looped, patches])
  // Those through horizontal managers lie in order in their channels.
  const faces = useMemo(() => {
    if (!ready || !toLay.length) return NO_FACES
    const loose = new Set(hanging.map((c) => c.input.id))
    return facesToLay({
      rack,
      ...rackFrameM(rack),
      doorM: bounds.door,
      pathways,
      ways: toLay.filter((w) => !loose.has(w.way.cable_id)),
    })
  }, [ready, rack, pathways, toLay, hanging, bounds])
  const laid = useLaidWays(faces)
  const everyWay = useMemo(() => {
    if (!ready && !room) return []
    if (!faces.length) return squaredWays
    const waits = new Set(faces.flatMap((f) => f.plugs.map((p) => p.id)))
    return squaredWays.flatMap((d) => {
      if (!waits.has(d.way.id)) return [d]
      // Not drawn until it is laid: its squared run cuts through the metal.
      // A room had that one before the rack came near, and keeps it.
      if (!laid) return room ? [d] : []
      const l = laid.get(d.way.id)
      return [l ? { ...d, laid: true, run: { ...d.run, points: l.points } } : d]
    })
  }, [ready, room, faces, laid, squaredWays])
  useEffect(() => {
    if (!loopStore) return
    loopStore.setLaid(
      rack.id,
      new Map(
        everyWay.flatMap((d) => (d.laid ? [[d.way.id, d.run.points]] : []))
      )
    )
    return () => loopStore.setLaid(rack.id, new Map())
  }, [loopStore, rack.id, everyWay])
  // A loop stands in for a route nobody accepted.
  const drawn = useMemo(() => {
    if (!loops.length) return everyWay
    const ids = new Set(loops.map((l) => l.cableId))
    return everyWay.filter((d) => !ids.has(d.way.cable_id))
  }, [everyWay, loops])

  // The tails no drawn way continues end in a taper (the rack view).
  const tails = ctx?.tails ?? false
  const tapers = useMemo(() => {
    if (!ready || !tails || !cords || !toLocal) return []
    const used = new Set<string>()
    if (mode !== "hide")
      for (const d of drawn)
        for (const e of d.way.ends) used.add(`${e.device}|${e.port}`)
    for (const l of loops)
      for (const e of l.cord.ends) used.add(`${e.device}|${e.port}`)
    return tailTapers(rack, cords, used, toLocal)
    // `cordVersion` stands for what `cords` holds.
  }, [ready, tails, cords, cordVersion, toLocal, mode, drawn, loops, rack])

  // A lit cable fades the others, and the plugs at their ends with them.
  useEffect(() => {
    if (!fade || lod !== "cables") return
    const ends = new Set<string>()
    if (selected != null && mode !== "hide") {
      fade.level = PICK_GHOST
      for (const d of drawn)
        if (d.way.cable_id !== selected)
          for (const e of d.way.ends) ends.add(`${e.device}|${e.port}`)
    }
    fade.set(`ways:${rack.id}`, ends)
  }, [fade, lod, selected, mode, drawn, rack.id])
  useEffect(
    () => () => fade?.set(`ways:${rack.id}`, new Set()),
    [fade, rack.id]
  )

  const fills = useMemo(
    () => (fill ? pathwayFills(pathways, ways) : null),
    [fill, pathways, ways]
  )
  const pick = (cableId: string) =>
    ctx?.onPick ? ctx.onPick(cableId) : ctx?.store.toggle(cableId)

  return (
    <group>
      {tier === "detail" && (
        <OwnPathways
          pathways={pathways}
          depth={depth}
          fills={fills}
          skipKit={kitDrawn}
        />
      )}
      {tier === "detail" && fills && (
        <FillMarks pathways={pathways} depth={depth} fills={fills} />
      )}
      {mode !== "hide" &&
        (lod === "cables" ? (
          <WayCables
            drawn={drawn}
            ghostAll={mode === "ghost"}
            dim={selected != null || followed != null}
            followed={followed}
            onPick={pick}
          />
        ) : (
          <WayBundles
            depth={depth}
            pathways={pathways}
            drawn={drawn}
            dim={selected != null}
          />
        ))}
      {loops.length > 0 && (
        <RackLoops
          rack={rack}
          tubes={loops}
          appear={room}
          all={
            selected != null
              ? PICK_GHOST
              : mode === "ghost"
                ? GHOST_OPACITY
                : null
          }
          lit={selected}
          portsFirst={portsFirst}
          followed={followed}
          selectedDevice={selectedDevice}
          onPick={pick}
        />
      )}
      {tier === "detail" && tapers.length > 0 && <Tapers tapers={tapers} />}
    </group>
  )
}

const NO_FACES: LayFace[] = []
const NO_WAYS: SceneWay[] = []
const NO_CORDS: RackCord[] = []

/** A fibre cord drawn without its plug: its jackets, and how far apart they
 * leave the port (an LC duplex), m. */
const FIBRE_JACKET = { radius: 0.0009, pitch: 0.00184, count: 2 }
const FIBRE_APART_M = 0.00625
/** Room left between a cord and a closed door (m). */
const DOOR_GAP_M = 0.003

/** What a rack's loops stay within: its opening, and a closed front door. */
function loopBounds(rack: SceneRack): SettleBounds {
  const look = rack.look
  const closed =
    look != null && isEnclosed(look.frame) && look.front_door !== "none"
  return {
    side: rackOpeningM(rack) / 2,
    door: closed ? -rackFrameM(rack).depthM / 2 + DOOR_GAP_M : null,
  }
}

/**
 * A rack's cords to draw as loops (rack frame): between two ports on the
 * front, near enough (`LOOP_SPAN_M`), without a recorded way. Not power
 * cords. A cord whose port is not placed yet waits for its model.
 */
export function rackCords(
  rack: SceneRack,
  list: readonly SceneCord[],
  cords: CordEndStore | null,
  toLocal: (p: Vec3) => Vec3
): RackCord[] {
  if (!list.length) return NO_CORDS
  const recorded = new Set(
    (rack.ways ?? [])
      .filter((w) => w.state === "recorded")
      .map((w) => w.cable_id)
  )
  const devices = new Map(rack.devices.map((d) => [d.id, d]))
  const { door } = loopBounds(rack)
  const out: RackCord[] = []
  for (const cord of list) {
    if (recorded.has(cord.cable_id) || cord.type.includes("power")) continue
    const ends = cord.ends.map((e) => {
      const dev = devices.get(e.device)
      if (!dev || e.kind.startsWith("power")) return null
      const at = wayEndRaw(
        rack,
        dev,
        e.port,
        cords?.get(e.device, e.port) ?? null,
        toLocal
      )
      if (!at || at.plugM < 0) return null
      const d = [0, 1, 2].map((i) => at.stub[i] - at.p[i])
      const l = Math.hypot(d[0], d[1], d[2])
      if (l < 1e-9) return null
      return { at, dir: [d[0] / l, d[1] / l, d[2] / l] as Vec3 }
    })
    const [a, b] = ends
    if (!a || !b || a.dir[2] > -0.5 || b.dir[2] > -0.5) continue
    if (Math.abs(a.at.p[1] - b.at.p[1]) > LOOP_SPAN_M) continue
    const kind = cordKind(cord.type)
    // The cable's own or its type's, else its connector's.
    const minBendMm =
      cord.min_bend_mm ?? (a.at.cord ?? b.at.cord)?.cable?.min_bend_mm
    const profile = wayProfile(
      a.at.cord,
      b.at.cord,
      toLocal,
      cord.outer_diameter_mm
    )
    const jacket =
      profile ??
      (kind === "fibre"
        ? sizedJacket(FIBRE_JACKET, cord.outer_diameter_mm)
        : {
            radius: wayDiameterMm(cord.type, cord.outer_diameter_mm) / 2000,
            pitch: 0,
            count: 1,
          })
    const radius = jacket.radius + (jacket.pitch * (jacket.count - 1)) / 2
    const apart = (e: WayEndRaw) =>
      e.cord || jacket.count !== 2 ? 0 : FIBRE_APART_M
    out.push({
      tube: {
        cableId: cord.cable_id,
        cord,
        color: wayColor(cord, a.at.cord ?? b.at.cord),
        radius,
        bend: bendLimit({ kind, minBendMm }),
        jacket,
        startUp: profile?.startUp ?? null,
        endUp: profile?.endUp ?? null,
        apart: [apart(a.at), apart(b.at)],
      },
      input: {
        id: cord.cable_id,
        numid: cord.numid,
        kind,
        radius,
        a: { p: a.at.p, dir: a.dir },
        b: { p: b.at.p, dir: b.dir },
        minBendMm,
        roomM:
          door == null ? null : Math.min(a.at.p[2], b.at.p[2]) - door - radius,
      },
    })
  }
  // Top to bottom, so the cords in front of one device are drawn together.
  return out.sort((p, q) => middleY(q) - middleY(p))
}

const middleY = ({ input: { a, b } }: RackCord) => (a.p[1] + b.p[1]) / 2

/**
 * The traced cables' ways in a view's racks, put in its trace
 * (trace-highlight), which draws them in the view's frame - whatever each
 * rack draws at its distance, so a trace reads from across the hall. Hide
 * puts none.
 */
export function WayTraceParts({
  plan,
  tiles,
}: {
  plan: ScenePayload["plan"]
  tiles: readonly SceneTile[]
}) {
  const ctx = useContext(CableWaysContext)
  const trace = ctx?.trace ?? null
  const traced = useTracedCables(trace)
  const cords = ctx?.cords ?? null
  const cordVersion = useSyncExternalStore(
    cords?.subscribe ?? noSubscribe,
    cords?.getVersion ?? noVersion,
    noVersion
  )
  const mode = useCableWaysMode()
  const loopStore = ctx?.loops ?? null
  const loopVersion = useSyncExternalStore(
    loopStore?.subscribe ?? noSubscribe,
    loopStore?.getVersion ?? noVersion,
    noVersion
  )
  const parts = useMemo(() => {
    const out: TracePart[] = []
    if (!traced.size || mode === "hide") return out
    for (const tile of tiles) {
      const rack = tile.rack
      const loops = rack ? loopStore?.of(rack.id) : undefined
      if (
        !rack ||
        ![
          ...(rack.ways ?? []).map((w) => w.cable_id),
          ...(loops?.keys() ?? []),
        ].some((id) => traced.has(id))
      )
        continue
      const {
        centre: [cx, cz],
        rotY,
      } = tileWorldPose(plan, tile)
      const c = Math.cos(rotY)
      const sn = Math.sin(rotY)
      const toLocal = (p: Vec3): Vec3 => {
        const dx = p[0] - cx
        const dz = p[2] - cz
        return [dx * c - dz * sn, p[1], dx * sn + dz * c]
      }
      const toWorld = (p: Vec3): Vec3 => [
        cx + p[0] * c + p[2] * sn,
        p[1],
        cz - p[0] * sn + p[2] * c,
      ]
      const pathways = new Map((rack.pathways ?? []).map((p) => [p.key, p]))
      const drawn = drawnWays({
        rack,
        pathways,
        lanes: rackLanes(pathways, rack.ways ?? []),
        cords,
        toLocal,
        approx: true,
      })
      const names = new Map(rack.devices.map((d) => [d.id, d.name]))
      for (const d of drawn) {
        if (!traced.has(d.way.cable_id) || loops?.has(d.way.cable_id)) continue
        const points = loopStore?.laidOf(rack.id)?.get(d.way.id)
        const part = wayTracePart(
          points ? { ...d, laid: true, run: { ...d.run, points } } : d,
          rack.id,
          names,
          toWorld
        )
        if (part) out.push(part)
      }
      const o = toWorld([0, 0, 0])
      const f = toWorld([0, 0, -1])
      const face: [number, number] = [f[0] - o[0], f[2] - o[2]]
      for (const id of traced) {
        const l = loops?.get(id)
        if (!l) continue
        const [a, b] = l.cord.ends.map(
          (e) => `${names.get(e.device) ?? ""} · ${e.port}`
        )
        out.push({
          key: `loop:${rack.id}:${id}`,
          cableId: id,
          points: l.points.map(toWorld),
          radius: l.radius,
          rank: 1,
          aLabel: a,
          bLabel: b,
          aFace: face,
          bFace: face,
        })
      }
    }
    return out
    // `cordVersion` stands for what `cords` holds.
  }, [traced, mode, tiles, plan, cords, cordVersion, loopStore, loopVersion])
  useEffect(() => {
    if (!trace) return
    parts.forEach((p) => trace.put(p))
    return () => parts.forEach((p) => trace.drop(p.key))
  }, [trace, parts])
  return null
}

/** How tight a cable is laid through a manager (m): what is recorded, else
 * about four times its jacket, and never more than its kind needs. */
export function layBend(
  recordedMm: number | undefined,
  jacketM: number,
  kind: CordKind
): number {
  if (recordedMm) return recordedMm / 1000
  return Math.min(4.1 * jacketM, bendLimit({ kind }))
}

/**
 * A rack's ways as drawn (rack frame): each way's dressed ends and its run
 * along its pathways, its width, colour and cord profile. `approx` places
 * a modelled device's unmarked port on its panel rather than waiting for
 * its model (from afar, and for a trace).
 */
export function drawnWays({
  rack,
  pathways,
  lanes,
  cords,
  toLocal,
  approx,
  lay,
  minBends,
}: {
  rack: SceneRack
  pathways: ReadonlyMap<string, ScenePathway>
  lanes: ReturnType<typeof rackLanes>
  cords: CordEndStore | null
  toLocal: ((p: Vec3) => Vec3) | undefined
  approx: boolean
  /** Filled with what way-lay needs to lay the ways through managers. */
  lay?: WayToLay[]
  /** The smallest bend recorded for a cable or its type (mm), by cable. */
  minBends?: ReadonlyMap<string, number>
}): Drawn[] {
  const ways = rack.ways ?? NO_WAYS
  const { depthM: depth, heightM: height, baseM, topUnitM } = rackFrameM(rack)
  const devices = new Map(rack.devices.map((d) => [d.id, d]))
  const { width, depth: rackDepth } = rackFootprintM(rack)
  const raw = (end: SceneWay["ends"][number] | undefined) => {
    const dev = end ? devices.get(end.device) : undefined
    if (!end || !dev) return null
    const cord = cords?.get(end.device, end.port) ?? null
    return wayEndRaw(rack, dev, end.port, cord, toLocal, approx)
  }
  // The port rows of the device's panel the port is on; without markers
  // (a model's ports), its face less a hair.
  const rowsOf = (e: WayEndRaw) => {
    const box = deviceBoxM(rack, e.dev, width, rackDepth)
    const marks = e.rear
      ? [...(e.dev.image_ports?.rear ?? []), ...syntheticPortMarkers(e.dev)]
      : (e.dev.image_ports?.front ?? [])
    return (
      portRowsM(box, marks) ?? {
        lo: box.y + (box.h - box.boxH) / 2,
        hi: box.y + (box.h + box.boxH) / 2,
      }
    )
  }
  const ends = ways.map((way) => {
    const a = way.ends.find((e) => e.end === "A")
    const b = way.ends.find((e) => e.end === "B")
    return {
      way,
      start: raw(way.end === "B" ? b : a),
      far: way.end === "AB" ? raw(b) : null,
    }
  })
  // Each cord's place in its panel's fan, nearest its manager first.
  const managerX = (way: SceneWay): number | null => {
    for (const h of way.hops) {
      const p = pathways.get(h.key)
      if (p && p.kind === "vertical")
        return rackLocal(depth, (p.geo as ManagerGeo).cx, 0, 0)[0]
    }
    return null
  }
  const fan = fanPlaces(
    ends.flatMap(({ way, start, far }) => {
      const mx = managerX(way)
      return (
        [
          ["s", start],
          ["f", far],
        ] as const
      ).flatMap(([tag, e]) =>
        e
          ? [
              {
                key: `${way.id}|${tag}`,
                group: `${e.dev.id}|${Math.sign(e.stub[2] - e.p[2])}`,
                dist: mx == null ? e.p[0] : Math.abs(e.p[0] - mx),
              },
            ]
          : []
      )
    })
  )
  const dressed = (way: SceneWay, tag: "s" | "f", e: WayEndRaw): PortAnchor =>
    e.plugM < 0
      ? { p: e.p, stub: e.stub }
      : dressAnchor(e, {
          plugM: e.plugM,
          rows: rowsOf(e),
          fan: fan.get(`${way.id}|${tag}`) ?? 0,
          diaMm: wayDiameterMm(way.type, way.outer_diameter_mm),
        })
  const out: Drawn[] = []
  for (const { way, start: s0, far: f0 } of ends) {
    if (!s0) continue
    const start = dressed(way, "s", s0)
    const far = f0 ? dressed(way, "f", f0) : null
    if (way.exit === "port" && !far) continue
    const run = wayRun({
      depthM: depth,
      heightM: height,
      baseM,
      topUnitM,
      pathways,
      way,
      lanes,
      start,
      far,
    })
    const profile = wayProfile(
      s0.cord,
      f0?.cord ?? null,
      toLocal,
      way.outer_diameter_mm
    )
    const dia = wayDiameterMm(way.type, way.outer_diameter_mm)
    const radius = profile
      ? profile.radius + (profile.pitch * (profile.count - 1)) / 2
      : dia / 2000
    lay?.push({
      way,
      start: s0,
      far: f0,
      run,
      radius,
      bend: layBend(
        minBends?.get(way.cable_id),
        2 * radius,
        cordKind(way.type)
      ),
    })
    out.push({
      way,
      run,
      dia,
      color: wayColor(way, s0.cord ?? f0?.cord ?? null),
      profile,
      faces: [endFace(s0), f0 ? endFace(f0) : null],
    })
  }
  return out
}

/**
 * A traced way as the trace draws it: its rounded run in the view's frame,
 * turned to run from the cable's A end toward its B end (a B end's way
 * starts at its port), at the cable's width - its cord's jackets side by
 * side where a cord is drawn.
 */
export function wayTracePart(
  d: Pick<Drawn, "way" | "run" | "dia" | "profile" | "laid"> &
    Partial<Pick<Drawn, "faces">>,
  rackId: string,
  names: ReadonlyMap<string, string>,
  toWorld?: (p: Vec3) => Vec3
): TracePart | null {
  const pts = d.laid ? d.run.points : roundCorners(d.run.points, WAY_BEND_M)
  if (pts.length < 2) return null
  const world = toWorld ? pts.map(toWorld) : pts
  const pr = d.profile
  const label = (end: "A" | "B") => {
    const e = d.way.ends.find((x) => x.end === end)
    return e ? `${names.get(e.device) ?? ""} · ${e.port}` : undefined
  }
  // A face's way out in the view's frame, level.
  const face = (z: number | null | undefined): [number, number] | null => {
    if (z == null) return null
    const o = toWorld ? toWorld([0, 0, 0]) : ([0, 0, 0] as Vec3)
    const f = toWorld ? toWorld([0, 0, z]) : ([0, 0, z] as Vec3)
    const h = Math.hypot(f[0] - o[0], f[2] - o[2])
    return h > 1e-9 ? [(f[0] - o[0]) / h, (f[2] - o[2]) / h] : null
  }
  const [startZ, farZ] = d.faces ?? [null, null]
  return {
    key: `way:${rackId}:${d.way.id}`,
    cableId: d.way.cable_id,
    points: d.way.end === "B" ? world.reverse() : world,
    radius: pr ? pr.radius + (pr.pitch * (pr.count - 1)) / 2 : d.dia / 2000,
    rank: d.way.end === "A" ? 0 : d.way.end === "B" ? 2 : 1,
    aLabel: label("A"),
    bLabel: label("B"),
    aFace: d.way.end === "B" ? null : face(startZ),
    bFace: d.way.end === "B" ? face(startZ) : face(farZ),
  }
}

// ── cables up close: one merged mesh ────────────────────────────────────────

function buildMerged(
  drawn: readonly Drawn[],
  want: (d: Drawn) => boolean
): CordMesh | null {
  return cordMesh(
    drawn.filter(want).map((d) => ({
      cableId: d.way.cable_id,
      points: d.run.points,
      bend: d.laid ? undefined : WAY_BEND_M,
      color: d.color,
      // The cord's jackets side by side, carried on from its tail.
      jacket: d.profile ?? { radius: d.dia / 2000, pitch: 0, count: 1 },
      startUp: d.profile?.startUp,
      endUp: d.profile?.endUp,
    })),
    { sides: drawn.some((d) => d.laid) ? LAID_RADIAL : RADIAL }
  )
}

/** The cable a picked triangle belongs to. */
export function rangeAt(
  ranges: CordMesh["ranges"],
  face: number
): string | null {
  const index = face * 3
  let lo = 0
  let hi = ranges.length - 1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    const r = ranges[mid]
    if (index < r.start) hi = mid - 1
    else if (index >= r.start + r.count) lo = mid + 1
    else return r.cableId
  }
  return null
}

function WayCables({
  drawn,
  ghostAll,
  dim,
  followed,
  onPick,
}: {
  drawn: readonly Drawn[]
  ghostAll: boolean
  dim: boolean
  /** Dimmed less than the others. */
  followed: string | null
  onPick: (cableId: string) => void
}) {
  // Recorded ways solid (Show), proposed ones see-through always.
  const solid = useMemo(
    () =>
      ghostAll
        ? null
        : buildMerged(
            drawn,
            (d) => d.way.state === "recorded" && d.way.cable_id !== followed
          ),
    [drawn, ghostAll, followed]
  )
  const ghost = useMemo(
    () =>
      buildMerged(
        drawn,
        (d) =>
          (ghostAll || d.way.state !== "recorded") &&
          d.way.cable_id !== followed
      ),
    [drawn, ghostAll, followed]
  )
  const follow = useMemo(
    () =>
      followed ? buildMerged(drawn, (d) => d.way.cable_id === followed) : null,
    [drawn, followed]
  )
  useEffect(() => () => follow?.geometry.dispose(), [follow])
  useEffect(() => () => solid?.geometry.dispose(), [solid])
  useEffect(() => () => ghost?.geometry.dispose(), [ghost])
  const [hover, setHover] = useState<{ at: Vec3; cableId: string } | null>(null)
  const byId = useMemo(
    () => new Map(drawn.map((d) => [d.way.cable_id, d])),
    [drawn]
  )
  const handlers = (ranges: CordMesh["ranges"]) => ({
    onClick: (e: ThreeEvent<MouseEvent>) => {
      const id = e.faceIndex != null ? rangeAt(ranges, e.faceIndex) : null
      if (!id) return
      e.stopPropagation()
      onPick(id)
    },
    onPointerMove: (e: ThreeEvent<PointerEvent>) => {
      const id = e.faceIndex != null ? rangeAt(ranges, e.faceIndex) : null
      if (!id) return
      e.stopPropagation()
      document.body.style.cursor = "pointer"
      if (hover?.cableId !== id) {
        const p = e.object.worldToLocal(e.point.clone())
        setHover({ at: [p.x, p.y, p.z], cableId: id })
      }
    },
    onPointerOut: () => {
      document.body.style.cursor = ""
      setHover(null)
    },
  })
  const hovered = hover ? byId.get(hover.cableId) : null
  return (
    <>
      {solid && (
        <mesh
          geometry={solid.geometry}
          castShadow={!dim}
          {...handlers(solid.ranges)}
        >
          <meshStandardMaterial
            key={dim ? "dim" : "solid"}
            vertexColors
            {...CORD_SURFACE}
            transparent={dim}
            opacity={dim ? PICK_GHOST : 1}
            depthWrite={!dim}
          />
        </mesh>
      )}
      {ghost && (
        <mesh
          geometry={ghost.geometry}
          renderOrder={PLUG_RENDER_ORDER}
          {...handlers(ghost.ranges)}
        >
          <meshStandardMaterial
            vertexColors
            {...CORD_SURFACE}
            transparent
            opacity={dim ? PICK_GHOST : GHOST_OPACITY}
            depthWrite={false}
          />
        </mesh>
      )}
      {follow && (
        <mesh
          geometry={follow.geometry}
          renderOrder={PLUG_RENDER_ORDER}
          {...handlers(follow.ranges)}
        >
          <meshStandardMaterial
            vertexColors
            {...CORD_SURFACE}
            transparent
            opacity={FOLLOW_OPACITY}
            depthWrite={false}
          />
        </mesh>
      )}
      {hovered && hover && (
        <CableHoverCard
          at={hover.at}
          label={hovered.way.label}
          ports={hovered.way.ends.map((e) => e.port)}
          proposed={hovered.way.state !== "recorded"}
        />
      )}
    </>
  )
}

/** The tails' tapers, one merged mesh; they take no pointer. */
function Tapers({
  tapers,
}: {
  tapers: readonly { points: Vec3[]; radii: number[]; color: string }[]
}) {
  const geometry = useMemo(
    () =>
      cordMesh(
        tapers.map((t) => ({
          cableId: "",
          ...t,
          jacket: { radius: 0, pitch: 0, count: 1 },
        })),
        { sides: RADIAL }
      )?.geometry ?? null,
    [tapers]
  )
  useEffect(() => () => geometry?.dispose(), [geometry])
  if (!geometry) return null
  return (
    <mesh geometry={geometry} raycast={() => null}>
      <meshStandardMaterial vertexColors {...CORD_SURFACE} />
    </mesh>
  )
}

// ── further off: one bundle per manager ─────────────────────────────────────

function WayBundles({
  depth,
  pathways,
  drawn,
  dim,
}: {
  depth: number
  pathways: ReadonlyMap<string, ScenePathway>
  drawn: readonly Drawn[]
  dim: boolean
}) {
  const list = useMemo(
    () =>
      bundles(
        depth,
        pathways,
        drawn.map((d) => ({ spans: d.run.spans, dia: d.dia, color: d.color }))
      ),
    [depth, pathways, drawn]
  )
  const ref = useRef<THREE.InstancedMesh>(null)
  const geometry = useMemo(
    () => new THREE.CylinderGeometry(1, 1, 1, BUNDLE_RADIAL, 1, false),
    []
  )
  useEffect(() => () => geometry.dispose(), [geometry])
  useLayoutEffect(() => {
    const m = ref.current
    if (!m) return
    const mat = new THREE.Matrix4()
    const c = new THREE.Color()
    list.forEach((b, i) => {
      mat.makeScale(b.radius, Math.max(b.y1 - b.y0, 0.01), b.radius)
      mat.setPosition(b.at[0], (b.y0 + b.y1) / 2, b.at[1])
      m.setMatrixAt(i, mat)
      m.setColorAt(i, c.set(b.color))
    })
    m.instanceMatrix.needsUpdate = true
    if (m.instanceColor) m.instanceColor.needsUpdate = true
    m.computeBoundingSphere()
  }, [list])
  if (!list.length) return null
  return (
    <instancedMesh
      key={list.length}
      ref={ref}
      args={[geometry, undefined, list.length]}
      raycast={() => null}
    >
      <meshStandardMaterial
        roughness={0.7}
        transparent={dim}
        opacity={dim ? PICK_GHOST : 1}
        depthWrite={!dim}
      />
    </instancedMesh>
  )
}

// ── managers and entries without a kit ──────────────────────────────────────

/**
 * A rack's managers and entries drawn in Danbyte's own style, where no kit
 * model draws them: a vertical manager as a thin-walled channel open on
 * the side its cables enter (`open`), with fingers at its pitch when it is
 * a finger manager or D-ring; an entry as a framed opening with its brush
 * on the roof or the floor. Coloured by the fill overlay when it is on.
 */
function OwnPathways({
  pathways,
  depth,
  fills,
  skipKit,
}: {
  pathways: ReadonlyMap<string, ScenePathway>
  depth: number
  fills: ReadonlyMap<string, string> | null
  /** The kit's model draws its own pathways: only the others here. */
  skipKit: boolean
}) {
  const boxes = useMemo(() => {
    const own = skipKit
      ? new Map([...pathways].filter(([, p]) => p.source !== "kit"))
      : pathways
    return ownBoxes(own, depth, fills)
  }, [pathways, depth, fills, skipKit])
  return <Boxes boxes={boxes} />
}

/** How wide a manager's fill strip is (m). */
const FILL_STRIP_M = 0.012

/** Over every vertical manager with the fill overlay on: a narrow coloured
 * strip down its front, so the manager - the kit's model or Danbyte's own -
 * keeps its look. */
function FillMarks({
  pathways,
  depth,
  fills,
}: {
  pathways: ReadonlyMap<string, ScenePathway>
  depth: number
  fills: ReadonlyMap<string, string>
}) {
  const boxes = useMemo(() => {
    const out: Box[] = []
    for (const p of pathways.values()) {
      const color = fills.get(p.key)
      if (!color || p.kind !== "vertical") continue
      const g = p.geo as ManagerGeo
      const [x0, , z0] = rackLocal(depth, g.x0, g.y0, 0)
      const [x1, , z1] = rackLocal(depth, g.x1, g.y1, 0)
      const front = Math.min(z0, z1)
      out.push({
        c: [(x0 + x1) / 2, (g.z0 + g.z1) / 2000, front - 0.003],
        s: [
          Math.min(FILL_STRIP_M, Math.abs(x1 - x0)),
          (g.z1 - g.z0) / 1000,
          0.002,
        ],
        color,
      })
    }
    return out
  }, [pathways, depth, fills])
  return <Boxes boxes={boxes} />
}

interface Box {
  c: Vec3
  s: Vec3
  color: string
  glow?: boolean
}

/** The boxes of `OwnPathways` (rack frame, m). */
export function ownBoxes(
  pathways: ReadonlyMap<string, ScenePathway>,
  depth: number,
  fills: ReadonlyMap<string, string> | null
): Box[] {
  const out: Box[] = []
  const T = 0.0015
  for (const p of pathways.values()) {
    // A manager keeps its own colour; its fill shows as a narrow strip
    // (FillMarks). A whole channel painted green, amber or red hid the
    // rack. An entry is small enough to take the colour itself.
    const color =
      p.kind === "entry" ? (fills?.get(p.key) ?? MANAGER_COLOR) : MANAGER_COLOR
    if (p.kind === "vertical" && isManager(p)) {
      const g = p.geo
      const [xa, , za] = rackLocal(depth, g.x0, g.y0, 0)
      const [xb, , zb] = rackLocal(depth, g.x1, g.y1, 0)
      const x0 = Math.min(xa, xb)
      const x1 = Math.max(xa, xb)
      const z0 = Math.min(za, zb)
      const z1 = Math.max(za, zb)
      const y0 = g.z0 / 1000
      const y1 = g.z1 / 1000
      const h = y1 - y0
      const cy = (y0 + y1) / 2
      const w = x1 - x0
      const d = z1 - z0
      const cx = (x0 + x1) / 2
      const cz = (z0 + z1) / 2
      // The rack frame's +x is the rack's left: the gear side of a left
      // manager is its -x face.
      const towardGear = p.side === "left" ? -1 : 1
      const open = g.open
      const walls: Box[] = []
      if (open !== "front")
        walls.push({ c: [cx, cy, z0 + T / 2], s: [w, h, T], color })
      if (open !== "rear")
        walls.push({ c: [cx, cy, z1 - T / 2], s: [w, h, T], color })
      if (open !== "inner")
        walls.push({
          c: [cx + (towardGear * (w - T)) / 2, cy, cz],
          s: [T, h, d],
          color,
        })
      if (open !== "outer")
        walls.push({
          c: [cx - (towardGear * (w - T)) / 2, cy, cz],
          s: [T, h, d],
          color,
        })
      out.push(...walls)
      if (g.pitch_mm && (p.subkind === "finger" || p.subkind === "d-ring")) {
        // Fingers along the open edge, one per pitch.
        const pitch = g.pitch_mm / 1000
        const n = Math.max(1, Math.floor(h / pitch))
        const fz = open === "rear" ? z1 : z0
        for (let i = 0; i < n; i++) {
          const y = y0 + (i + 0.5) * pitch
          for (const sx of [-1, 1])
            out.push({
              c: [cx + (sx * (w - 0.006)) / 2, y, fz],
              s: [0.006, pitch * 0.35, 0.02],
              color,
            })
        }
      }
    } else if (p.kind === "entry") {
      const g = p.geo as EntryGeo
      const [x, y, z] = rackLocal(depth, g.x, g.y, g.z)
      const w = g.w / 1000
      const d = g.d / 1000
      const lift = p.surface === "bottom" ? 0.002 : 0.003
      const yy = p.surface === "bottom" ? y + lift : y + lift
      out.push(
        { c: [x, yy, z - d / 2], s: [w, 0.004, 0.008], color },
        { c: [x, yy, z + d / 2], s: [w, 0.004, 0.008], color },
        { c: [x - w / 2, yy, z], s: [0.008, 0.004, d], color },
        { c: [x + w / 2, yy, z], s: [0.008, 0.004, d], color },
        {
          c: [x, yy - 0.001, z],
          s: [w - 0.008, 0.002, d * 0.25],
          color: BRUSH_COLOR,
        }
      )
    }
  }
  return out
}

function Boxes({ boxes }: { boxes: readonly Box[] }) {
  const ref = useRef<THREE.InstancedMesh>(null)
  const geometry = useMemo(() => new THREE.BoxGeometry(1, 1, 1), [])
  useEffect(() => () => geometry.dispose(), [geometry])
  useLayoutEffect(() => {
    const m = ref.current
    if (!m) return
    const mat = new THREE.Matrix4()
    const c = new THREE.Color()
    boxes.forEach((b, i) => {
      mat.makeScale(b.s[0], b.s[1], b.s[2])
      mat.setPosition(b.c[0], b.c[1], b.c[2])
      m.setMatrixAt(i, mat)
      m.setColorAt(i, c.set(b.color))
    })
    m.instanceMatrix.needsUpdate = true
    if (m.instanceColor) m.instanceColor.needsUpdate = true
    m.computeBoundingSphere()
  }, [boxes])
  if (!boxes.length) return null
  return (
    <instancedMesh
      key={boxes.length}
      ref={ref}
      args={[geometry, undefined, boxes.length]}
      castShadow
      receiveShadow
      raycast={() => null}
    >
      <meshStandardMaterial roughness={0.6} metalness={0.3} />
    </instancedMesh>
  )
}
