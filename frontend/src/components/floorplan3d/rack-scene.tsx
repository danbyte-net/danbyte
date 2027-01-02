import { useContext, useEffect, useMemo, useRef, useState } from "react"
import type { ComponentProps, ReactNode } from "react"
import { Camera } from "lucide-react"
import { useQuery } from "@tanstack/react-query"
import * as THREE from "three"

import { api } from "@/lib/api"
import { legendIsEmpty } from "@/lib/faceplate-colors"
import { CablesOffContext } from "@/lib/cables-off"
import { useStacksMode } from "@/lib/stacks-pref"
import { stackOf } from "@/lib/stacks"
import { useCableShapeChoice, useCableWaysMode } from "@/lib/cable-ways-pref"
import { setLidsShown, useLidsShown, useViewKey } from "@/lib/lids-pref"
import { CableWayStore } from "@/lib/cable-way-store"
import { CordEndStore } from "@/lib/cord-run"
import { PickedWayCard } from "@/components/cable-way-pick-card"
import { useDeviceLedsPayload } from "@/lib/use-device-leds"
import { usePortLabelsShown } from "@/lib/port-labels-pref"
import { useDrawnPluggables } from "@/lib/ports-outlined"
import { useMe } from "@/lib/use-me"
import { ConnectedRacksToggle } from "@/components/connected-racks-toggle"
import { FaceplateLegend } from "@/components/device-faceplate"
import { Loading } from "@/components/loading"
import { PortsToggle } from "@/components/ports-toggle"
import { RackDisplayMenu } from "@/components/rack-display-menu"
import { ViewButtons } from "@/components/view-buttons"
import { BarButton } from "@/components/map-toolbar"
import { QueryError } from "@/components/query-error"
import { StackCableCard, StackCablesMenu } from "@/components/stack-cable-tools"
import { useLegendCollector } from "@/components/speed-scale"
import { PartMarkerMenu, useCanSetPartStatus } from "@/components/part-status"
import { useDeviceMenus } from "@/components/model-viewer-menus"
import type { PartMarkerAt } from "@/components/part-status"

import type { FlyToRequest } from "./camera-rig"
import { rowBox, rowViewpoint } from "./connected-racks"
import { ConnectedRacks } from "./connected-racks-3d"
import { useConnectedRacks } from "./use-connected-racks"
import { useEscapeLadder } from "./escape"
import { ViewControl } from "./view-control"
import { ViewMenu } from "./view-menu"
import {
  CARD_PLACE,
  DeviceHud,
  PortHud,
  rackPortPosition,
  useCardPlace,
} from "./hud-cards"
import {
  OBJECT_VIEWS,
  SOLO_PLAN,
  fitDistance,
  objectViewpoint,
  soloTile,
} from "./object-view"
import type { ObjectView } from "./object-view"
import { RackHud } from "./rack-hud"
import { RackMesh } from "./rack-mesh"
import { CableWaysContext, WayTraceParts } from "./cable-ways-3d"
import { TraceControls, TraceHighlight, TraceHopLabel } from "./trace-highlight"
import { TraceStore } from "./trace-store"
import { ManagerHud } from "./manager-hud"
import { CableStores, useNaturalWays, usePortCable } from "./natural-cables"
import type { CableWaysScene } from "./cable-ways-3d"
import { newModelBudget, useDrawnModelDevices } from "./rack-model-draw"
import {
  StackCables,
  StackSceneContext,
  newStackScene,
  useStackScene,
} from "./stack-scene"
import type { Sel } from "./rack-mesh"
import {
  NoWebGL,
  ShadowFloor,
  Stage,
  downloadStagePng,
  objectLights,
  storedRenderQuality,
} from "./stage"
import type { StageCapture } from "./stage"
import { rackFootprintM, webglSupported } from "./world"
import type { SceneRack } from "./world"

/** One rack's 3D geometry - `GET /api/racks/{id}/scene/`, the same object a
 * rack tile carries in a floor plan's scene. */
export function useRackScene(rackId: string) {
  return useQuery({
    queryKey: ["rack-scene", rackId],
    queryFn: () => api<SceneRack>(`/api/racks/${rackId}/scene/`),
    staleTime: 30_000,
  })
}

/**
 * One rack on its own in 3D, for its page: the room's rack - open frame,
 * its devices at their true U positions wearing their type's front and
 * rear photos - and nothing else. Drag turns it, the wheel zooms; Front and
 * Rear look straight at either face, a double-click on a device frames it.
 * The ports on the photos are coloured as the room colours them - cabled by
 * speed, free faint, disabled grey, live SNMP where it is polled - and a
 * port held for a cable amber; this rack is the one the page is about, so
 * its ports resolve without a click. Click a device or a port for its card.
 * PNG saves the view.
 *
 * Lazy-load it: three.js stays in its own chunk. `lead` goes first on the
 * toolbar - the page's 2D | 3D switch.
 */
export function RackScene({
  rackId,
  lead,
  cableId = null,
}: {
  rackId: string
  lead?: ReactNode
  /** A cable to light the way of from the start (the Way card's Show in
   * rack). */
  cableId?: string | null
}) {
  const supported = useMemo(webglSupported, [])
  const scene = useRackScene(rackId)
  const toolbar = (controls?: ReactNode) => (
    <div
      data-part="rack-toolbar"
      className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2"
    >
      {lead}
      {controls}
    </div>
  )
  if (!supported)
    return (
      <div>
        {toolbar()}
        <NoWebGL className="h-[40rem] max-h-[80vh]" />
      </div>
    )
  if (scene.isError)
    return (
      <div>
        {toolbar()}
        <QueryError error={scene.error} />
      </div>
    )
  if (!scene.data)
    return (
      <div>
        {toolbar()}
        <Loading className="h-[40rem] max-h-[80vh]" />
      </div>
    )
  return (
    // A view of its own for each rack: Open rack goes from one to the next.
    <StackRoot key={rackId}>
      <WaysRoot cableId={cableId}>
        <RackView rack={scene.data} toolbar={toolbar} />
      </WaysRoot>
    </StackRoot>
  )
}

/** The view's cable ways (cable-ways-3d): the picked cable, for the canvas
 * and the card. */
function WaysRoot({
  cableId,
  children,
}: {
  cableId: string | null
  children: ReactNode
}) {
  // The cords drawn in the rack (port-plugs publish them): a way starts at
  // its plug's tail, and a tail no way continues ends in a taper.
  const [base] = useState<CableWaysScene>(() => {
    const store = new CableWayStore()
    if (cableId) store.select(cableId)
    return {
      store,
      cords: new CordEndStore(),
      tails: true,
      trace: new TraceStore(),
    }
  })
  const natural = useCableShapeChoice(storedRenderQuality()).value === "natural"
  return (
    <CableStores ways={useNaturalWays(base, natural)} fade>
      {children}
    </CableStores>
  )
}

/** The view's switch stacks (stack-scene), for the canvas and the cards;
 * the canvas bridges the context in. */
function StackRoot({ children }: { children: ReactNode }) {
  const [stackScene] = useState(newStackScene)
  return (
    <StackSceneContext.Provider value={stackScene}>
      {children}
    </StackSceneContext.Provider>
  )
}

export default RackScene

function RackView({
  rack,
  toolbar,
}: {
  rack: SceneRack
  toolbar: (controls?: ReactNode) => ReactNode
}) {
  const quality = useMemo(storedRenderQuality, [])
  // Read once here and handed down, as the room does: a device must not
  // subscribe to /api/me on its own.
  const { faceplatePortLabels, faceplatePortLabelColor } = useMe()
  const portLabelsShown = usePortLabelsShown()
  const tile = useMemo(() => soloTile(rack.id, { rack }), [rack])
  // The connected racks beside it (connected-racks): a row, and the cables
  // to them.
  const connected = useConnectedRacks(rack)
  const { row } = connected
  const tiles = useMemo(() => [tile, ...row.map((n) => n.tile)], [tile, row])
  const box = useMemo(
    () => (row.length ? rowBox(rack, row) : null),
    [rack, row]
  )
  const links = useMemo(() => {
    const names = new Map(tiles.map((t) => [t.id, t.rack!.name]))
    return new Map(
      row.flatMap((n) =>
        n.link.cables.map((c) => [
          c.cable_id,
          {
            cable_id: c.cable_id,
            label: c.label,
            ends: c.ends.map((e) => ({ ...e, rackName: names.get(e.rack) })),
          },
        ])
      )
    )
  }, [tiles, row])
  // The rack's model budget and LED request, held here so the stacks in
  // the same answer reach the stack cables and the device card.
  const [budget] = useState(newModelBudget)
  const { devices: leds, stacks } = useDeviceLedsPayload(
    useDrawnModelDevices(budget)
  )
  // All cables off in this view: it isn't kept, so that no other view opens
  // without them.
  const [cables, setCables] = useState(true)
  const stacksChoice = useStacksMode()
  const waysChoice = useCableWaysMode()
  const stacksMode = cables ? stacksChoice : "hide"
  const waysMode = cables ? waysChoice : "hide"
  const ways = useContext(CableWaysContext)!
  const pluggables = useDrawnPluggables()
  const { width, depth, height } = rackFootprintM(rack)
  const size = Math.max(
    width,
    depth,
    height,
    ...(box ? [box.max[0], -box.min[0]].map((x) => 2 * x) : [])
  )
  const dist = fitDistance({ width, height, depth })
  const sceneRef = useRef<HTMLDivElement | null>(null)
  const viewpoint = (v: ObjectView) => {
    if (!box)
      return objectViewpoint(
        height,
        dist,
        OBJECT_VIEWS[v].yaw,
        OBJECT_VIEWS[v].pitch
      )
    const el = sceneRef.current
    return rowViewpoint(
      box,
      v,
      el?.clientHeight ? el.clientWidth / el.clientHeight : 2
    )
  }
  const [start] = useState(() => viewpoint("angle"))

  const [picked3d, setSelection] = useState<Sel | null>(null)
  // What was picked in a rack that is gone again goes with it.
  const selTile = tiles.find((t) => t.id === picked3d?.tileId) ?? null
  const selection = selTile ? picked3d : null
  const selRack = selTile?.rack ?? rack
  const neighbour = row.find((n) => n.tile === selTile) ?? null
  // The stack cables' picked one (stack-cable-tools); a click on a port
  // with a stack cable picks that cable.
  const stackLinks = useStackScene()!.links
  const portSel = selection?.kind === "port" ? selection : null
  useEffect(() => {
    if (portSel?.deviceId && portSel.portName)
      stackLinks.selectPort(portSel.deviceId, portSel.portName)
  }, [stackLinks, portSel?.deviceId, portSel?.portName])
  usePortCable({
    ways,
    rack: selRack,
    port: portSel,
    also: links,
    hidden: waysMode === "hide",
    portsFirst: pluggables === "ghost",
  })
  // A right-click on a disk or a PSU: its part's statuses at the pointer.
  const canSetStatus = useCanSetPartStatus()
  const [partMenu, setPartMenu] = useState<PartMarkerAt | null>(null)
  // A right-click on a port or a module bay: the device menus.
  const deviceMenus = useDeviceMenus()
  const card = useCardPlace()
  const { content: legend, report: onLegend } = useLegendCollector()
  const flyToRef = useRef<FlyToRequest | null>(null)
  const invalidateRef = useRef<(() => void) | null>(null)
  const captureRef = useRef<StageCapture | null>(null)

  const [view] = useState(() => new ViewControl())
  const lidsShown = useLidsShown(waysMode)
  useViewKey(
    "l",
    () => setLidsShown(!lidsShown),
    () => view.over
  )
  useViewKey(
    "k",
    () => setCables(!cables),
    () => view.over
  )
  const openPartMenu = (at: PartMarkerAt) => {
    view.claim(true)
    setPartMenu(at)
  }
  const clearMarks = () => {
    const marked = !!selection || !!ways.store.selected
    setSelection(null)
    ways.store.select(null)
    return marked
  }
  useEscapeLadder(
    { clear: clearMarks },
    view,
    !!selection || !!ways.store.selected
  )

  // The side the view was last asked for: the racks that come and go are
  // looked at from it.
  const sideRef = useRef<ObjectView>("angle")
  const look = (v: ObjectView) => {
    sideRef.current = v
    const vp = viewpoint(v)
    flyToRef.current = {
      target: new THREE.Vector3(...vp.target),
      position: new THREE.Vector3(...vp.position),
    }
    // A DOM button and a demand frameloop: kick the frame the rig needs.
    invalidateRef.current?.()
  }
  const shownIds = connected.settled ? row.map((n) => n.link.id).join() : ""
  const framed = useRef("")
  useEffect(() => {
    if (connected.on && !connected.settled) return
    if (framed.current === shownIds) return
    framed.current = shownIds
    look(sideRef.current)
    // Only when the racks in the row change.
  }, [connected.on, connected.settled, shownIds])
  const picked =
    selection?.kind === "device" || selection?.kind === "port"
      ? (selRack.devices.find((d) => d.id === selection.deviceId) ?? null)
      : null

  // What the page's own rack and the ones beside it are drawn with.
  const shared = {
    plan: SOLO_PLAN,
    leds,
    budget,
    selection,
    showUNumbers: true,
    showNames: false,
    shellMode: "cutaway",
    portLabelSource: portLabelsShown ? faceplatePortLabels : "",
    portLabelColor: faceplatePortLabelColor,
    onFlyTo: (target: THREE.Vector3, position: THREE.Vector3) => {
      flyToRef.current = { target, position }
      // Only a ref changed: kick the frame the rig reads it in.
      invalidateRef.current?.()
    },
    onLegend,
    onDeviceMenu: (dev, target, at) => {
      setPartMenu(null)
      view.claim(deviceMenus.open(dev, target, at))
    },
    onPortMenu: canSetStatus
      ? (sel: Sel, at) =>
          sel.deviceId &&
          sel.portName &&
          openPartMenu({
            ...at,
            deviceId: sel.deviceId,
            marker: sel.portName,
            side: sel.portSide === "model" ? undefined : sel.portSide,
          })
      : undefined,
  } satisfies Omit<ComponentProps<typeof RackMesh>, "tile" | "onSelect">

  return (
    <div>
      {toolbar(
        <>
          <div className="flex items-center gap-1">
            <BarButton onClick={() => look("front")}>Front</BarButton>
            <BarButton onClick={() => look("rear")}>Rear</BarButton>
          </div>
          <PortsToggle />
          <ConnectedRacksToggle
            on={connected.on}
            none={connected.none}
            more={connected.more}
            capped={connected.capped}
            onMore={connected.showMore}
          />
          {stacksMode !== "hide" && <StackCablesMenu store={stackLinks} />}
          <RackDisplayMenu
            quality={quality}
            cables={cables}
            onCables={setCables}
          />
          <BarButton
            onClick={() =>
              downloadStagePng(captureRef.current, `${rack.name}-3d.png`)
            }
          >
            <Camera /> PNG
          </BarButton>
        </>
      )}
      <div
        ref={sceneRef}
        data-part="scene"
        className="relative h-[40rem] max-h-[80vh] w-full"
        onPointerDown={card.onPointerDown}
      >
        <Stage
          quality={quality}
          camera={{ position: start.position, far: dist * 10 + 20 }}
          lights={objectLights(size)}
          controls={{
            target: start.target,
            maxDistance:
              Math.max(dist, box ? rowViewpoint(box, "front", 1.2).dist : 0) *
              2,
            bounds: box ?? undefined,
            requestRef: flyToRef,
            keyboard: false,
            view,
          }}
          stamp={`${selection?.tileId ?? ""}|${selection?.deviceId ?? ""}|${selection?.portName ?? ""}|${tiles.length}`}
          invalidateRef={invalidateRef}
          captureRef={captureRef}
          onPointerMissed={clearMarks}
        >
          <CablesOffContext.Provider value={!cables}>
            <RackMesh
              {...shared}
              tile={tile}
              engaged
              plugsFirst
              markReserved
              plate={!row.length}
              // The rack itself is the page: a click on its frame picks
              // nothing, and lets go of what was picked.
              onSelect={(sel) => setSelection(sel.kind === "rack" ? null : sel)}
            />
            {row.length > 0 && (
              <ConnectedRacks
                tile={tile}
                row={row}
                rack={{ ...shared, markReserved: true, onSelect: setSelection }}
              />
            )}
          </CablesOffContext.Provider>
          <StackCables stacks={stacks} mode={stacksMode} />
          <WayTraceParts plan={SOLO_PLAN} tiles={tiles} />
          <TraceHighlight />
          <ShadowFloor size={size * 3} />
        </Stage>
        <ViewButtons onReset={() => look("angle")} besideBar />
        {neighbour && selection?.kind === "rack" && (
          <RackHud
            tile={neighbour.tile}
            liveState={null}
            cables={{ to: rack.name, count: neighbour.link.cable_count }}
            className={CARD_PLACE[card.place]}
          />
        )}
        {picked && selection?.kind === "device" && (
          <DeviceHud
            tile={selTile ?? tile}
            dev={picked}
            stack={stackOf(leds, picked.id)}
            className={CARD_PLACE[card.place]}
          />
        )}
        {selection?.kind === "manager" && selection.deviceId && (
          <ManagerHud
            rack={selRack}
            id={selection.deviceId}
            onPickCable={(id) => ways.store.select(id)}
            className={CARD_PLACE[card.place]}
          />
        )}
        {picked && selection?.kind === "port" && (
          <PortHud
            device={picked}
            position={rackPortPosition(selTile ?? tile, picked)}
            selection={selection}
            showReserved
            className={CARD_PLACE[card.place]}
          />
        )}
        <StackCableCard store={stackLinks} />
        <PickedWayCard
          store={ways.store}
          ways={selRack.ways ?? []}
          links={links}
          loops={ways.loops}
          className="right-2 bottom-2"
          trace={
            <>
              <TraceControls store={ways.trace} className="mt-1.5" />
              <TraceHopLabel store={ways.trace} />
            </>
          }
        />
        <ViewMenu view={view}>
          <PartMarkerMenu menu={partMenu} onClose={() => setPartMenu(null)} />
          {deviceMenus.menus}
        </ViewMenu>
      </div>
      {/* The room's key, to what the faces actually draw - under the view,
          as the 2D plate keeps its own, so it never sits under a card. */}
      {!legendIsEmpty(legend) && (
        <FaceplateLegend className="mt-3" observed content={legend} />
      )}
    </div>
  )
}
