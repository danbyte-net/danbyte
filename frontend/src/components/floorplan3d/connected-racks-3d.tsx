import { useContext, useEffect, useMemo, useState } from "react"
import type { ComponentProps } from "react"

import { roundCorners } from "@/lib/cord-run"
import { useDrawnCableWays } from "@/lib/ports-outlined"

import { CableWaysContext, useWaySelected } from "./cable-ways-3d"
import {
  deviceSites,
  endsOf,
  runTracePart,
  runTube,
  useCordVersion,
} from "./cable-trace-3d"
import type { CableRun, EndRun } from "./cable-trace-3d"
import { MergedCables } from "./cable-tubes-3d"
import type { CableTube } from "./cable-tubes-3d"
import { layDiameterM } from "./tray-lay"
import type { Vec3 } from "./way-geometry"
import { bundleRuns, cableOf, rowRoom } from "./connected-racks"
import type { Neighbour, RowRun } from "./connected-racks"
import { useCordEnds } from "./cord-ends"
import { GHOST_OPACITY } from "./port-plugs"
import { RackMesh } from "./rack-mesh"
import { FaceLabel } from "./text-sprite"
import { useTracedCables } from "./trace-store"
import { rackFootprintM } from "./world"
import type { SceneTile } from "./world"

/** Nearer than this (m) a connected rack is drawn in detail. */
const DETAIL_M = 5
/** The cables of the others while one rack is pointed at, or a cable is
 * lit. */
const DIM = 0.12

/**
 * The connected racks of a rack's 3D view and the cables to them. Each is a
 * rack of the room (rack-mesh), plain until one comes near it or selects it;
 * the cables are runs of the room (cable-trace-3d) in trays that are not
 * drawn, one bundle to each rack.
 */
export function ConnectedRacks({
  tile,
  row,
  rack: shared,
}: {
  /** The page's own rack. */
  tile: SceneTile
  row: readonly Neighbour[]
  /** What every rack of the view is drawn with. */
  rack: Omit<ComponentProps<typeof RackMesh>, "tile">
}) {
  const [over, setOver] = useState<string | null>(null)
  const { selection, onSelect } = shared
  return (
    <>
      <RackPlate tile={tile} />
      {row.map((n) => (
        <group key={n.link.id}>
          <RackMesh
            {...shared}
            tile={n.tile}
            plate={false}
            detailM={DETAIL_M}
            // The first click is for the rack, the next for what is in it.
            onSelect={(sel) =>
              onSelect(
                selection?.tileId === n.tile.id
                  ? sel
                  : { kind: "rack", tileId: n.tile.id }
              )
            }
            onHover={(on) =>
              setOver((was) =>
                on ? n.link.id : was === n.link.id ? null : was
              )
            }
          />
          <RackPlate tile={n.tile} cables={n.link.cable_count} />
        </group>
      ))}
      <RowCables
        tile={tile}
        row={row}
        over={row.some((n) => n.link.id === over) ? over : null}
      />
    </>
  )
}

/** A rack's name over it, and how many cables go there, on both sides: the
 * row is looked at from the rear too. No wider than its place in the row. */
function RackPlate({ tile, cables }: { tile: SceneTile; cables?: number }) {
  const { width, depth, height } = rackFootprintM(tile.rack!)
  const x = tile.x + tile.w / 2
  const line = (text: string, y: number, heightM: number) =>
    [-1, 1].map((side) => (
      <FaceLabel
        key={`${text}${side}`}
        text={text}
        heightM={heightM}
        maxWidthM={width + 0.45}
        align="center"
        rotation={[0, side < 0 ? Math.PI : 0, 0]}
        position={[x, height + y, side * (depth / 2 + 0.01)]}
      />
    ))
  return (
    <>
      {line(tile.rack!.name, cables == null ? 0.09 : 0.19, 0.11)}
      {cables != null &&
        line(`${cables} ${cables === 1 ? "cable" : "cables"}`, 0.08, 0.08)}
    </>
  )
}

/** The corners of the cables between the racks (m). */
const BEND_M = 0.05
/** How many cables go up side by side at a rack's corner. */
const CORNER_COLS = 4

/** An end's way from its port to where it goes straight up. */
function riser(end: EndRun, corner: Map<string, number>, dia: number): Vec3[] {
  // A way through the rack comes out at a place of its own.
  if (end.entry.length < 3) return end.entry
  const { tile, chanX, z, stubZ } = end.local
  const key = `${tile.id}|${chanX > 0}|${end.rear}`
  const slot = corner.get(key) ?? 0
  corner.set(key, slot + 1)
  const [x, y, d] = end.entry[end.entry.length - 1]
  const pitch = dia + 0.001
  return [
    ...end.entry.slice(0, -1),
    [
      x + Math.sign(chanX) * (slot % CORNER_COLS) * pitch,
      y,
      d + Math.sign(stubZ - z) * Math.floor(slot / CORNER_COLS) * pitch,
    ],
  ]
}

function RowCables({
  tile,
  row,
  over,
}: {
  tile: SceneTile
  row: readonly Neighbour[]
  /** The rack pointed at: its cables stand out. */
  over: string | null
}) {
  const ctx = useContext(CableWaysContext)
  const mode = useDrawnCableWays()
  const ways = mode !== "hide"
  const trace = ctx?.trace ?? null
  const traced = useTracedCables(trace)
  const lit = useWaySelected()
  const cords = useCordEnds()
  const version = useCordVersion(cords)
  const { scene, runs, exits } = useMemo(
    () => rowRoom(tile, row, ways),
    [tile, row, ways]
  )
  const sites = useMemo(() => deviceSites(scene), [scene])
  const drawn = useMemo(() => {
    const out: {
      rackId: string
      runId: string
      cp: RowRun["path"]
      run: CableRun
      tube: CableTube
    }[] = []
    // How many go up at each rack's corner so far, for a place of their own.
    const corner = new Map<string, number>()
    const bundles = new Map<string, RowRun[]>()
    for (const r of runs) {
      const key = `${r.rackId}|${r.y}`
      bundles.set(key, [...(bundles.get(key) ?? []), r])
    }
    for (const list of bundles.values()) {
      const cables = list.map(({ rackId, path }) => {
        const dia = layDiameterM(path.type, path.outer_diameter_mm)
        const { A, B, ends } = endsOf(scene, sites, path, cords, exits)
        const [a, b] = [A, B].map((e) => riser(e, corner, dia))
        return { rackId, path, dia, a, b, ends }
      })
      for (const { cable, points } of bundleRuns(
        cables,
        list[0].y,
        list[0].z
      )) {
        const { path, dia, rackId, ends } = cable
        const bend = path.min_bend_mm ? path.min_bend_mm / 1000 : 4 * dia
        const run: CableRun = {
          points: roundCorners(points, Math.max(bend, BEND_M)),
          a: ends[0],
          b: ends[1],
          laid: dia,
        }
        const cp = { ...path, id: cableOf(path.id) }
        const tube = { ...runTube(cp, run, 1), cableId: cp.id }
        out.push({ rackId, runId: path.id, cp, run, tube })
      }
    }
    return out
    // `version` stands for what `cords` holds.
  }, [scene, sites, runs, cords, version, exits])
  // A lit cable is drawn by the trace, on from its ways in both racks.
  useEffect(() => {
    if (!trace || !traced.size) return
    const parts = drawn.flatMap((d) =>
      traced.has(d.cp.id)
        ? [{ ...runTracePart(d.cp, d.run), key: `run:${d.runId}` }]
        : []
    )
    parts.forEach((p) => trace.put(p))
    return () => parts.forEach((p) => trace.drop(p.key))
  }, [trace, traced, drawn])
  const racks = useMemo(
    () =>
      row.map((n) => ({
        id: n.link.id,
        tubes: drawn.flatMap((d) => (d.rackId === n.link.id ? [d.tube] : [])),
      })),
    [row, drawn]
  )
  return racks.map((r) => (
    <MergedCables
      key={r.id}
      tubes={r.tubes}
      hidden={traced}
      xray={false}
      dim={
        lit != null || (over != null && over !== r.id)
          ? DIM
          : mode === "ghost"
            ? GHOST_OPACITY
            : null
      }
      order={0}
      onSelect={(id) => ctx?.store.toggle(id)}
    />
  ))
}
