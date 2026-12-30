import {
  useContext,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import { useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import { Html } from "@react-three/drei"
import { useQuery } from "@tanstack/react-query"
import * as THREE from "three"

import type { FacePort, FacePorts } from "@/lib/api"
import type { PortTransceiver } from "@/lib/port-plugs"
import { fetchFacePortsBatched } from "@/lib/face-ports-batch"
import { modelPortHex, outlinedPortHex, portLocal } from "@/lib/model-ports"
import {
  MARKER_FILL_OPACITY,
  MARKER_FILL_OPACITY_OVER_PART,
  growOutline,
  markerBox,
  markerLook,
  markerShape,
  rimOut,
  rimRoom,
  rimWidth,
  roundedRect,
  shapeKey,
} from "@/lib/port-marker-look"
import type {
  MarkerLook,
  MarkerMode,
  MarkerShape,
} from "@/lib/port-marker-look"
import type { PointerMenuAt } from "@/components/pointer-menu"
import type { ModelPort, V3 } from "@/lib/model-ports"
import {
  normalizePortName,
  useObservedPorts,
} from "@/components/device-faceplate"

import { CordFadeContext } from "./cord-fade"
import { PORT_MARKERS_KEY } from "./port-pick"
import { KeepInView } from "./keep-in-view"
import { useOnParts } from "./part-motion"
import { MARKER_RENDER_ORDER, usePlugOverlay } from "./plug-overlay"

/**
 * The ports mapped onto a floor device's 3D model, each drawn as its own
 * opening (lib/port-marker-look): a rounded rectangle exactly the size the
 * model's `port:` anchor names (export spec size extras) - else the
 * standard box for the port's type - turned with the anchor and standing a
 * hair in front of the opening. Quiet by default: a free port draws
 * nothing until hovered, a cabled one a wash and a rim, a held one an amber
 * rim; `outlineAll` rims every port. Coloured by port state - live SNMP
 * where the device was polled, else cable and speed - from the room's
 * batched face-ports request, so the colours land with everything else's.
 *
 * Hover names the port, its state, the far end and its VLAN; click selects
 * it (the room's port card); double-click flies to it. The caller mounts
 * this only up close (`markersVisible`), so a hall of devices draws none.
 * The Overview's model viewer and the floor plan panel draw the same
 * markers on the model they frame.
 *
 * A port with a part seated in it (port-plugs) draws its wash on the
 * part's front - the transceiver's nose, the cord's mating face - not at
 * the cage mouth behind it, while the parts are ghosted and whenever it
 * is hovered or selected. Its rim always stands on the part's front, so the
 * colour shows round a plug or transceiver that covers the opening. Round a
 * part, over ghosted ones and outlining every port, the rims draw thicker. The depth test stays on: a marker never shows through the
 * chassis from behind or the side.
 */

/** A port's pick volume: a unit box from the opening (z 0) out to z 1,
 * scaled to the opening and to how far out its plug reaches - a free port
 * keeps a sliver, a plugged one covers its plug (port-plugs), so the plug
 * hovers and right-clicks as its port. */
const HIT_BOX = new THREE.BoxGeometry(1, 1, 1).translate(0, 0, 0.5)
/** How far a seated plug reaches out of its port (m): the body, boot and
 * the part's 40 mm cable stub (export spec §13). */
export const PLUG_REACH_M = 0.06
/** A free port's pick depth (m): flat as the opening. */
const HIT_DEPTH_M = 0.0005

/** How far (m) a port at `at` (portLocal) sits inside the model's box along
 * its outward normal `n`: 0 on the surface. The box is the device's hit
 * box - x and z centred, y from 0 to the height. */
export function depthToBox(at: V3, n: V3, size: V3): number {
  const lo: V3 = [-size[0] / 2, 0, -size[2] / 2]
  const hi: V3 = [size[0] / 2, size[1], size[2] / 2]
  let t = Infinity
  for (let i = 0; i < 3; i++) {
    if (n[i] > 1e-6) t = Math.min(t, (hi[i] - at[i]) / n[i])
    else if (n[i] < -1e-6) t = Math.min(t, (lo[i] - at[i]) / n[i])
  }
  return Number.isFinite(t) && t > 0 ? t : 0
}
const _m = new THREE.Matrix4()
const _r = new THREE.Matrix4()
const _q = new THREE.Quaternion()
const _p = new THREE.Vector3()
const _s = new THREE.Vector3()
const _u = new THREE.Vector3()
const _v = new THREE.Vector3()
const _n = new THREE.Vector3()
const _c = new THREE.Color()
/** How far a marker stands in front of the opening (m): over it, never in
 * the faceplate. The rim sits a little further out than the wash. */
const LIFT_M = 0.001
const RIM_LIFT_M = 0.0013

export interface MappedPortPick {
  port: FacePort
  /** Device-local position (m) and outward normal. */
  at: V3
  normal: V3
}

/** A port's state in words, for its hover card. */
export function portStateText(fp: FacePort): string {
  if (!fp.id) return "no port"
  if (!fp.enabled) return "disabled"
  if (fp.connected) return "cabled"
  if (fp.cable_state === "reserved") return "reserved"
  return "free"
}

export function ModelPortMarkers({
  deviceId,
  size,
  selectedPort,
  onSelect,
  onFly,
  onMenu,
  outlineAll = false,
  plugged,
  transceivers,
  onHoverChange,
  frame = null,
}: {
  deviceId: string
  /** The fitted model's upright size (m). */
  size: V3
  /** The fit (device-model fitMatrix), for the ports in a part that moves;
   * without it those are left out. */
  frame?: THREE.Matrix4 | null
  /** The ports (by name) a plug is seated in: their pick reaches over the
   * plug. */
  plugged?: ReadonlySet<string>
  /** The transceivers recorded in the ports (by name), for the hover card. */
  transceivers?: ReadonlyMap<string, PortTransceiver>
  /** The mapped port selected in the room (its marker name), if any. */
  selectedPort: string | null
  /** Without it the markers only show state and leave the pointer alone
   * (another member of a stack). */
  onSelect?: (pick: MappedPortPick) => void
  onFly?: (pick: MappedPortPick) => void
  /** Right-click on a port, at the pointer. */
  onMenu?: (pick: MappedPortPick, at: PointerMenuAt) => void
  /** Rim every port (mapping, inspection), not only the ones that carry
   * something. */
  outlineAll?: boolean
  /** The hovered port (by name), or null, on a change. */
  onHoverChange?: (port: string | null) => void
}) {
  const facePorts = useQuery({
    queryKey: ["device-face-ports", deviceId],
    queryFn: (): Promise<FacePorts> => fetchFacePortsBatched(deviceId),
    staleTime: 30_000,
  })
  const observed = useObservedPorts(deviceId)
  // The parts seated in the ports: their fronts, whether they're ghosted.
  const plugOverlay = usePlugOverlay()
  const frontsKey = plugOverlay?.frontsKey ?? ""
  const ghosting = plugOverlay?.ghost ?? false
  const ports = useMemo(
    () => (facePorts.data?.model ?? []).filter((p) => p.p && p.n),
    [facePorts.data]
  )
  // Keyed on the names: the set is rebuilt on every render.
  const pluggedKey = plugged ? [...plugged].sort().join("\u0000") : ""
  const inside = plugOverlay?.inside
  const closed = useMemo(
    () =>
      ports
        .filter((fp) => !inside?.has(fp.marker))
        .map((fp) => ({
          port: fp,
          part: fp.part,
          at: portLocal(fp.p!, size),
          normal: fp.n!,
          // A recessed port (a stepped front, a jack under a ledge) reaches
          // out to the model's box, or the device's own hit box takes it.
          reach: Math.max(
            pluggedKey && pluggedKey.split("\u0000").includes(fp.name)
              ? PLUG_REACH_M
              : 0,
            fp.part ? 0 : depthToBox(portLocal(fp.p!, size), fp.n!, size)
          ),
          recess: fp.part ? 0 : depthToBox(portLocal(fp.p!, size), fp.n!, size),
          front: plugOverlay?.fronts.get(fp.name) ?? 0,
          seated: !!pluggedKey && pluggedKey.split("\u0000").includes(fp.name),
          shape: markerShape(
            {
              n: fp.n!,
              s: fp.s,
              u: fp.u,
              r: fp.r,
              o: fp.o,
              kind: fp.kind,
              type: fp.type,
            },
            size
          ),
        })),
    // `frontsKey` stands for the overlay's fronts.
    [ports, inside, size, pluggedKey, frontsKey, plugOverlay]
  )
  const placed = useOnParts(closed, frame, turnShape)
  const hexes = useMemo(
    () =>
      placed.map((pk) =>
        (outlineAll ? outlinedPortHex : modelPortHex)(
          pk.port,
          pk.port.kind === "interface"
            ? observed?.get(normalizePortName(pk.port.name))
            : undefined
        )
      ),
    [placed, observed, outlineAll]
  )
  const index = useMemo(() => new Map(placed.map((pk, i) => [pk, i])), [placed])
  const lookOf = useCallback(
    (pk: (typeof placed)[number], mode: MarkerMode) =>
      markerLook(
        pk.port,
        hexes[index.get(pk) ?? -1] ?? MODEL_PORT_TEMPLATE,
        mode,
        outlineAll
      ),
    [hexes, index, outlineAll]
  )
  const selected =
    selectedPort == null
      ? -1
      : placed.findIndex((pk) => pk.port.marker === selectedPort)
  // The hovered and selected ports keep their parts solid.
  const [hovered, setHovered] = useState<string | null>(null)
  const selectedName = selected >= 0 ? placed[selected].port.name : null
  useEffect(() => {
    plugOverlay?.setSolid(
      [hovered, selectedName].filter((n): n is string => !!n)
    )
  }, [plugOverlay, hovered, selectedName])
  useEffect(() => {
    if (!plugOverlay) return
    return () => plugOverlay.setSolid([])
  }, [plugOverlay])
  // Its cable stays while the others in front fade (cord-fade).
  const fade = useContext(CordFadeContext)
  const pointed =
    hovered != null
      ? (placed.find((pk) => pk.port.name === hovered)?.port.cable_id ?? null)
      : null
  useEffect(() => {
    if (!fade || !pointed) return
    fade.point(pointed)
    return () => {
      if (fade.pointed === pointed) fade.point(null)
    }
  }, [fade, pointed])
  const hoverChange = useRef(onHoverChange)
  hoverChange.current = onHoverChange
  useEffect(() => {
    hoverChange.current?.(hovered)
  }, [hovered])
  useEffect(() => () => hoverChange.current?.(null), [])
  return (
    <MarkerMesh
      placed={placed}
      lookOf={lookOf}
      forward={ghosting}
      thickRim={outlineAll || ghosting}
      passive={!onSelect}
      onHoverChange={(pk) => setHovered(pk?.port.name ?? null)}
      selected={selected >= 0 ? selected : null}
      onSelect={onSelect}
      onFly={onFly}
      onMenu={onMenu}
      card={(pk) => (
        <ModelPortCard
          port={pk.port}
          transceiver={transceivers?.get(pk.port.name)}
        />
      )}
    />
  )
}

/** A device type's mapped ports: no device, so no state - one neutral
 * colour, the name on hover. */
export const MODEL_PORT_TEMPLATE = "#a1a1aa"

export function TemplatePortMarkers({
  ports,
  size,
  outlineAll = false,
  frame = null,
}: {
  ports: readonly ModelPort[]
  size: V3
  outlineAll?: boolean
  frame?: THREE.Matrix4 | null
}) {
  const inside = usePlugOverlay()?.inside
  const closed = useMemo(
    () =>
      ports
        .filter((mp) => !inside?.has(mp.name))
        .map((mp) => ({
          port: mp,
          part: mp.part,
          at: portLocal(mp.p, size),
          normal: mp.n,
          shape: markerShape(
            { n: mp.n, s: mp.s, u: mp.u, r: mp.r, o: mp.o, kind: mp.kind },
            size
          ),
        })),
    [ports, inside, size]
  )
  const placed = useOnParts(closed, frame, turnShape)
  const lookOf = useCallback(
    (_pk: unknown, mode: MarkerMode) =>
      markerLook({}, MODEL_PORT_TEMPLATE, mode, outlineAll),
    [outlineAll]
  )
  return (
    <MarkerMesh
      placed={placed}
      lookOf={lookOf}
      thickRim={outlineAll}
      card={(pk) => (
        <div className="ml-3 -translate-y-1/2 rounded-md border border-border bg-popover/95 px-2 py-1.5 text-[11px] whitespace-nowrap text-popover-foreground shadow-md">
          <span className="font-mono font-semibold">{pk.port.name}</span>
        </div>
      )}
    />
  )
}

/** A port's shape turned with the part it sits in. */
function turnShape<T extends { shape: MarkerShape }>(
  port: T,
  dir: (v: V3) => V3
): T {
  const { u, v, n } = port.shape
  return { ...port, shape: { ...port.shape, u: dir(u), v: dir(v), n: dir(n) } }
}

function shapeOf(points: [number, number][]): THREE.Shape {
  return new THREE.Shape(points.map(([x, y]) => new THREE.Vector2(x, y)))
}

/** The wash and the rim for one opening size: the opening itself, and a
 * thin ring just outside it, so the port's own edge stays in view. */
function openingGeometries(
  s: Pick<MarkerShape, "w" | "h" | "r" | "outline">,
  thick = false,
  /** How far the rim may reach outside the opening (rimRoom); what does
   * not fit there is drawn inside it. */
  room = Infinity
): {
  fill: THREE.BufferGeometry
  rim: THREE.BufferGeometry
} {
  const rim = rimWidth(s.w, s.h, thick)
  const out = Math.min(rim, Math.max(0, room))
  // Never more than a third of the opening's short side inward.
  const inn = Math.min(rim - out, Math.min(s.w, s.h) / 3)
  if (s.outline) {
    const ring = shapeOf(growOutline(s.outline, out))
    const hole = growOutline(s.outline, -inn)
    ring.holes.push(
      new THREE.Path(hole.map(([x, y]) => new THREE.Vector2(x, y)))
    )
    return {
      fill: new THREE.ShapeGeometry(shapeOf(s.outline)),
      rim: new THREE.ShapeGeometry(ring),
    }
  }
  const inner = roundedRect(s.w, s.h, s.r)
  const ring = shapeOf(
    roundedRect(s.w + 2 * out, s.h + 2 * out, s.r > 0 ? s.r + out : 0)
  )
  const hole =
    inn > 0
      ? roundedRect(s.w - 2 * inn, s.h - 2 * inn, Math.max(0, s.r - inn))
      : inner
  ring.holes.push(new THREE.Path(hole.map(([x, y]) => new THREE.Vector2(x, y))))
  return {
    fill: new THREE.ShapeGeometry(shapeOf(inner)),
    rim: new THREE.ShapeGeometry(ring),
  }
}

/** The right button's travel (px) still read as a click, not a pan. */
const MENU_SLOP_PX = 4

interface Shaped {
  at: V3
  normal: V3
  shape: MarkerShape
  /** How far out of the port its pick reaches (m): a seated plug's. */
  reach?: number
  /** How far the port lies behind the device's front (m). */
  recess?: number
  /** How far out of the opening the part seated in it ends (m): where
   * its wash moves to (plug-overlay). */
  front?: number
  /** A part is seated in it: the thicker rim, round the part. */
  seated?: boolean
}

/**
 * How far out of its opening each marker's wash and rim stand (m): on the
 * front of the part seated in the port (`front`) for every port while
 * `forward` (the parts ghosted), else for the hovered and selected ones
 * only - their parts stay solid, so their wash must stand in front.
 */
export function markerLifts(
  placed: readonly Pick<Shaped, "front">[],
  forward: boolean,
  hover: number | null,
  selected: number | null
): number[] {
  return placed.map((pk, i) =>
    forward || i === hover || i === selected ? (pk.front ?? 0) : 0
  )
}

/** The pose of a marker: at `at`, lifted `lift` along its normal, its X
 * across the opening, Y up it, Z out of the port. */
function pose(pk: Shaped, lift: number, sx: number, sy: number, sz = 1) {
  const { u, v, n } = pk.shape
  _r.makeBasis(_u.set(...u), _v.set(...v), _n.set(...n))
  _q.setFromRotationMatrix(_r)
  _p.set(...pk.at).addScaledVector(_n, lift)
  return _m.compose(_p, _q, _s.set(sx, sy, sz))
}

/**
 * Port markers on a model's surface, each its opening's shape facing out
 * along its normal: a wash where the port carries something and a rim
 * where the look asks for one (markerLook), instanced per opening size,
 * over an invisible rectangle per port that takes the pointer. Hover
 * names the port; click selects; double-click flies to it; a right-click
 * (not a pan) opens the caller's menu.
 */
function MarkerMesh<TPick extends Shaped>({
  placed,
  lookOf,
  forward = false,
  thickRim = false,
  passive = false,
  onHoverChange,
  selected = null,
  onSelect,
  onFly,
  onMenu,
  card,
}: {
  placed: TPick[]
  lookOf: (pick: TPick, mode: MarkerMode) => MarkerLook
  /** Every wash on its port's part front (markerLifts). */
  forward?: boolean
  /** The thicker rim (rimWidth). */
  thickRim?: boolean
  /** Colours only: no hover, no pick. */
  passive?: boolean
  /** The hovered marker, or null, on a change. */
  onHoverChange?: (pick: TPick | null) => void
  /** The selected marker's index, if any. */
  selected?: number | null
  onSelect?: (pick: TPick) => void
  onFly?: (pick: TPick) => void
  onMenu?: (pick: TPick, at: PointerMenuAt) => void
  card: (pick: TPick) => React.ReactNode
}) {
  const invalidate = useThree((s) => s.invalidate)
  const hitRef = useRef<THREE.InstancedMesh>(null)
  const [hover, setHover] = useState<number | null>(null)
  const rightDown = useRef<{ x: number; y: number } | null>(null)
  const hoverChange = useRef(onHoverChange)
  hoverChange.current = onHoverChange
  const hoverPick = hover != null ? (placed[hover] ?? null) : null
  useEffect(() => {
    hoverChange.current?.(hoverPick)
  }, [hoverPick])

  // A rim stops halfway to the next port, so it never covers a neighbour.
  const rooms = useMemo(() => rimRoom(placed), [placed])
  // One geometry pair per opening size; a 48-port row has one or two.
  const groups = useMemo(() => {
    const byKey = new Map<string, number[]>()
    placed.forEach((pk, i) => {
      const k = `${shapeKey(pk.shape)}${pk.seated ? "|seated" : ""}`
      const list = byKey.get(k)
      if (list) list.push(i)
      else byKey.set(k, [i])
    })
    return [...byKey.entries()].map(([key, members]) => ({
      key,
      members,
      geo: openingGeometries(
        placed[members[0]].shape,
        thickRim || placed[members[0]].seated,
        Math.min(...members.map((i) => rooms[i]))
      ),
    }))
  }, [placed, thickRim, rooms])
  useEffect(
    () => () => {
      for (const g of groups) {
        g.geo.fill.dispose()
        g.geo.rim.dispose()
      }
    },
    [groups]
  )
  const looks = useMemo(
    () =>
      placed.map((pk, i) =>
        lookOf(pk, i === selected ? "selected" : i === hover ? "hover" : "idle")
      ),
    [placed, lookOf, hover, selected]
  )
  const lifts = useMemo(
    () => markerLifts(placed, forward, hover, selected),
    [placed, forward, hover, selected]
  )

  useLayoutEffect(() => {
    const hit = hitRef.current
    if (!hit) return
    placed.forEach((pk, i) => {
      const rim = Math.min(
        rimWidth(pk.shape.w, pk.shape.h, thickRim || pk.seated),
        rooms[i]
      )
      const box = markerBox(pk.shape)
      hit.setMatrixAt(
        i,
        pose(
          pk,
          LIFT_M,
          box.w + 2 * rim,
          box.h + 2 * rim,
          Math.max(pk.reach ?? 0, HIT_DEPTH_M)
        )
      )
    })
    hit.count = placed.length
    hit.instanceMatrix.needsUpdate = true
    hit.computeBoundingSphere()
    invalidate()
  }, [placed, thickRim, rooms, invalidate])

  // The cursor is the page's: never leave it a pointer after unmount.
  useEffect(
    () => () => {
      document.body.style.cursor = ""
    },
    []
  )

  if (placed.length === 0) return null
  const hot = hover != null ? placed[hover] : null
  const pick = (e: ThreeEvent<MouseEvent>) =>
    e.instanceId != null ? placed[e.instanceId] : null
  return (
    <>
      {!passive && (
        <instancedMesh
          // A new count needs a new buffer.
          key={`hit-${placed.length}`}
          ref={hitRef}
          args={[HIT_BOX, undefined, placed.length]}
          userData={{ [PORT_MARKERS_KEY]: true }}
          onPointerMove={(e) => {
            e.stopPropagation()
            if (e.instanceId == null) return
            // Every move, not only a new port's: crossing a quad's diagonal
            // is a new hit to r3f, which outs the port first.
            setHover(e.instanceId)
            if (onSelect) document.body.style.cursor = "pointer"
          }}
          onPointerOut={() => {
            setHover(null)
            document.body.style.cursor = ""
          }}
          onClick={(e) => {
            const pk = pick(e)
            if (!pk || !onSelect) return
            e.stopPropagation()
            onSelect(pk)
          }}
          onDoubleClick={(e) => {
            const pk = pick(e)
            if (!pk || !onFly) return
            e.stopPropagation()
            onFly(pk)
          }}
          onPointerDown={
            onMenu
              ? (e) => {
                  if (e.nativeEvent.button !== 2) return
                  rightDown.current = {
                    x: e.nativeEvent.clientX,
                    y: e.nativeEvent.clientY,
                  }
                }
              : undefined
          }
          onPointerUp={
            onMenu
              ? (e) => {
                  const from = rightDown.current
                  rightDown.current = null
                  if (e.nativeEvent.button !== 2 || !from) return
                  const { clientX: x, clientY: y } = e.nativeEvent
                  if (Math.hypot(x - from.x, y - from.y) > MENU_SLOP_PX) return
                  const pk = pick(e)
                  if (!pk) return
                  e.stopPropagation()
                  onMenu(pk, { x, y })
                }
              : undefined
          }
        >
          {/* Takes the pointer, draws nothing. */}
          <meshBasicMaterial visible={false} side={THREE.DoubleSide} />
        </instancedMesh>
      )}
      {groups.map((g) => (
        <OpeningGroup
          key={g.key}
          placed={placed}
          members={g.members}
          looks={looks}
          lifts={lifts}
          fillGeo={g.geo.fill}
          rimGeo={g.geo.rim}
          overPart={forward}
          outlined={thickRim}
        />
      ))}
      {hot && (
        <Html
          position={hot.at}
          zIndexRange={[20, 0]}
          style={{ pointerEvents: "none" }}
        >
          <KeepInView>{card(hot)}</KeepInView>
        </Html>
      )}
    </>
  )
}

/** The washes and rims of the markers sharing one opening size. A marker
 * the look leaves bare shrinks to nothing. */
function OpeningGroup({
  placed,
  members,
  looks,
  lifts,
  fillGeo,
  rimGeo,
  overPart = false,
  outlined = false,
}: {
  placed: readonly Shaped[]
  members: readonly number[]
  looks: readonly MarkerLook[]
  /** Each marker's distance out past its opening (markerLifts). */
  lifts: readonly number[]
  fillGeo: THREE.BufferGeometry
  rimGeo: THREE.BufferGeometry
  /** The washes lie on ghosted parts: the stronger fill. */
  overPart?: boolean
  /** Every port is outlined (rimOut). */
  outlined?: boolean
}) {
  const invalidate = useThree((s) => s.invalidate)
  const fillRef = useRef<THREE.InstancedMesh>(null)
  const rimRef = useRef<THREE.InstancedMesh>(null)
  useLayoutEffect(() => {
    const fill = fillRef.current
    const rim = rimRef.current
    if (!fill || !rim) return
    members.forEach((i, j) => {
      const pk = placed[i]
      const look = looks[i]
      const out = lifts[i] ?? 0
      const f = look.fill ? 1 : 0
      fill.setMatrixAt(j, pose(pk, LIFT_M + out, f, f))
      fill.setColorAt(j, _c.set(look.fill ?? "#000000"))
      const r = look.rim ? 1 : 0
      rim.setMatrixAt(j, pose(pk, RIM_LIFT_M + rimOut(pk, out, outlined), r, r))
      rim.setColorAt(j, _c.set(look.rim ?? "#000000"))
    })
    for (const im of [fill, rim]) {
      im.count = members.length
      im.instanceMatrix.needsUpdate = true
      if (im.instanceColor) im.instanceColor.needsUpdate = true
      im.computeBoundingSphere()
    }
    invalidate()
  }, [placed, members, looks, lifts, outlined, invalidate])
  return (
    <>
      <instancedMesh
        key={`fill-${members.length}`}
        ref={fillRef}
        args={[fillGeo, undefined, members.length]}
        renderOrder={MARKER_RENDER_ORDER}
      >
        <meshBasicMaterial
          toneMapped={false}
          transparent
          opacity={
            overPart ? MARKER_FILL_OPACITY_OVER_PART : MARKER_FILL_OPACITY
          }
          depthWrite={false}
          side={THREE.DoubleSide}
        />
      </instancedMesh>
      <instancedMesh
        key={`rim-${members.length}`}
        ref={rimRef}
        args={[rimGeo, undefined, members.length]}
        renderOrder={MARKER_RENDER_ORDER}
      >
        {/* Full strength, but drawn with the see-through things so it can
            come after the ghosted pluggables (PLUG_RENDER_ORDER). */}
        <meshBasicMaterial
          toneMapped={false}
          side={THREE.DoubleSide}
          transparent
          opacity={1}
          depthWrite={false}
        />
      </instancedMesh>
    </>
  )
}

/** The hover card: name, state, the transceiver in it, far end, VLAN. */
function ModelPortCard({
  port,
  transceiver,
}: {
  port: FacePort
  transceiver?: PortTransceiver
}) {
  const far = port.peer
    ? `${port.peer.device} · ${port.peer.port}`
    : port.connected
      ? "Cabled"
      : null
  return (
    <div className="ml-3 -translate-y-1/2 rounded-md border border-border bg-popover/95 px-2 py-1.5 text-[11px] whitespace-nowrap text-popover-foreground shadow-md">
      <div className="flex items-center gap-2">
        <span className="font-mono font-semibold">{port.name}</span>
        <span className="text-muted-foreground">{portStateText(port)}</span>
      </div>
      {transceiver && (transceiver.part_id || transceiver.serial) && (
        <div className="font-mono text-muted-foreground">
          {[transceiver.part_id, transceiver.serial]
            .filter(Boolean)
            .join(" · ")}
        </div>
      )}
      {far && <div className="font-mono text-muted-foreground">{far}</div>}
      {port.reservation?.note && (
        <div className="max-w-64 truncate text-muted-foreground">
          {port.reservation.note}
        </div>
      )}
      {port.vlan && (
        <div className="text-muted-foreground">
          VLAN <span className="num">{port.vlan.vlan_id}</span>
          {port.vlan.name ? ` · ${port.vlan.name}` : ""}
        </div>
      )}
    </div>
  )
}
