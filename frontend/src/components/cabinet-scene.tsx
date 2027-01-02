import { useCallback, useContext, useMemo, useRef, useState } from "react"
import type { ReactNode } from "react"
import { Camera, DoorClosed, DoorOpen } from "lucide-react"
import * as THREE from "three"

import type { Cabinet, ImagePortMarker } from "@/lib/api"
import { CableWayStore } from "@/lib/cable-way-store"
import { useCableWaysMode } from "@/lib/cable-ways-pref"
import { CablesOffContext } from "@/lib/cables-off"
import { CordEndStore } from "@/lib/cord-run"
import { legendIsEmpty } from "@/lib/faceplate-colors"
import { setLidsShown, useLidsShown, useViewKey } from "@/lib/lids-pref"
import { usePortLabelsShown } from "@/lib/port-labels-pref"
import { useMe } from "@/lib/use-me"
import { PickedWayCard } from "@/components/cable-way-pick-card"
import { FaceplateLegend } from "@/components/device-faceplate"
import { PortsToggle } from "@/components/ports-toggle"
import { CabinetDisplayMenu } from "@/components/rack-display-menu"
import { ViewButtons } from "@/components/view-buttons"
import { BarButton } from "@/components/map-toolbar"
import { useLegendCollector } from "@/components/speed-scale"
import { PartMarkerMenu, useCanSetPartStatus } from "@/components/part-status"
import { useDeviceMenus } from "@/components/model-viewer-menus"
import type { PartMarkerAt } from "@/components/part-status"
import {
  CabinetDeviceHoverHud,
  CabinetDeviceHud,
  CabinetPortHoverHud,
  CabinetPortHud,
  createHoverStore,
  deviceHoverKey,
  portHoverKey,
} from "@/components/floorplan3d/cabinet-hud"
import { useCabinetCables } from "@/components/floorplan3d/cabinet-cables-3d"
import { CabinetMesh } from "@/components/floorplan3d/cabinet-mesh"
import { CableWaysContext } from "@/components/floorplan3d/cable-ways-3d"
import type { CableWaysScene } from "@/components/floorplan3d/cable-ways-3d"
import { CableStores } from "@/components/floorplan3d/natural-cables"
import {
  TraceControls,
  TraceHighlight,
  TraceHopLabel,
} from "@/components/floorplan3d/trace-highlight"
import { TraceStore } from "@/components/floorplan3d/trace-store"
import { CARD_PLACE, useCardPlace } from "@/components/floorplan3d/hud-cards"
import type { FlyToRequest } from "@/components/floorplan3d/camera-rig"
import { useEscapeLadder } from "@/components/floorplan3d/escape"
import { ViewControl } from "@/components/floorplan3d/view-control"
import { ViewMenu } from "@/components/floorplan3d/view-menu"
import {
  OBJECT_VIEWS,
  SOLO_PLAN,
  fitDistance,
  objectViewpoint,
  sceneCabinetOf,
  soloTile,
} from "@/components/floorplan3d/object-view"
import type { ObjectView } from "@/components/floorplan3d/object-view"
import {
  NoWebGL,
  ShadowFloor,
  Stage,
  downloadStagePng,
  objectLights,
  storedRenderQuality,
} from "@/components/floorplan3d/stage"
import type { StageCapture } from "@/components/floorplan3d/stage"
import { cabinetBoxM, webglSupported } from "@/components/floorplan3d/world"

/** What was clicked inside: a device, or a port on its photo. */
type Picked = {
  deviceId: string
  port?: { marker: string; kind: string; side?: "front" | "model" }
} | null

/**
 * A cabinet on its own in 3D - the Plate's 3D view on the cabinet page.
 * The room's cabinet, door open to start with: the plate, its rails and the
 * devices on them at their true size, their front photos on their faces and
 * the ports marked on the photos coloured by their state, as in the room.
 * Drag turns it, the wheel zooms; Front and Rear look straight at either
 * side, and a double-click on it is Front. Hover a device or a port for its
 * card, click it to keep the card with the way to its page. Its cables run
 * through the wiring ducts; a click on one lights it. The key to the
 * ports' colours sits under the view. PNG saves the view.
 *
 * Lazy: the 3D stack stays in its own chunk, loaded when 3D is picked.
 * `lead` is the 2D | 3D switch, first on the toolbar as on the 2D plate's.
 */
export default function CabinetScene(props: CabinetSceneProps) {
  const [ways] = useState<CableWaysScene>(() => ({
    store: new CableWayStore(),
    cords: new CordEndStore(),
    tails: true,
    trace: new TraceStore(),
  }))
  return (
    <CableStores ways={ways} fade={false}>
      <CabinetView {...props} />
    </CableStores>
  )
}

interface CabinetSceneProps {
  cabinet: Cabinet
  lead?: ReactNode
  /** Draw only these devices - a PLC station's modules (#570). */
  only?: ReadonlySet<string>
  /** No door: a station's 3D view shows its modules as they hang. */
  doorless?: boolean
}

const NO_WAYS: never[] = []

function CabinetView({
  cabinet,
  lead,
  only,
  doorless = false,
}: CabinetSceneProps) {
  const supported = useMemo(webglSupported, [])
  const quality = useMemo(storedRenderQuality, [])
  const solo = useMemo(() => sceneCabinetOf(cabinet), [cabinet])
  const tile = useMemo(
    () => soloTile(cabinet.id, { cabinet: solo }),
    [cabinet.id, solo]
  )
  const box = cabinetBoxM(solo)
  const size = Math.max(box.width, box.height, box.depth)
  // Framed for the door standing open: it swings out on the left and
  // toward you, nearer the eye than the box, so stand back about twice
  // the width and look between the box and its door. The panel is never
  // narrower than 4:3, the aspect the distance is fitted to.
  const dist = fitDistance({ ...box, width: box.width * 2.1 })
  const viewpoint = (v: ObjectView, open: boolean) =>
    objectViewpoint(
      box.height,
      dist,
      OBJECT_VIEWS[v].yaw,
      OBJECT_VIEWS[v].pitch,
      open ? [box.width * 0.2, -box.width * 0.2] : [0, 0]
    )
  const start = viewpoint("angle", true)

  const [doorOpen, setDoorOpen] = useState(true)
  const [picked, setPicked] = useState<Picked>(null)
  // A right-click on a part: its statuses at the pointer.
  const canSetStatus = useCanSetPartStatus()
  const [partMenu, setPartMenu] = useState<PartMarkerAt | null>(null)
  // A right-click on a port or a module bay: the device menus.
  const deviceMenus = useDeviceMenus()
  const card = useCardPlace()
  const [hover] = useState(createHoverStore)
  const hoverDevice = useCallback(
    (tileId: string, deviceId: string, on: boolean) =>
      hover.set(deviceHoverKey(tileId, deviceId), on),
    [hover]
  )
  const [portHover] = useState(createHoverStore)
  const hoverPort = useCallback(
    (tileId: string, deviceId: string, marker: ImagePortMarker, on: boolean) =>
      portHover.set(
        portHoverKey({
          tileId,
          deviceId,
          marker: marker.name,
          kind: marker.kind,
        }),
        on
      ),
    [portHover]
  )
  // The ports' key, and their labels as the deployment prints them.
  const { content: legend, report: onLegend } = useLegendCollector()
  const { faceplatePortLabels, faceplatePortLabelColor } = useMe()
  const portLabelsShown = usePortLabelsShown()
  const flyToRef = useRef<FlyToRequest | null>(null)
  const invalidateRef = useRef<(() => void) | null>(null)
  const captureRef = useRef<StageCapture | null>(null)

  // Its cables: a station's view has none.
  const ways = useContext(CableWaysContext)!
  const [cables, setCables] = useState(true)
  const waysMode = useCableWaysMode()
  const lidsShown = useLidsShown(cables ? waysMode : "hide")
  const paths = useCabinetCables(cabinet.id, supported && !only).data?.cables
  const links = useMemo(
    () =>
      new Map(
        (paths ?? []).map((c) => [
          c.id,
          {
            cable_id: c.id,
            label: c.label,
            ends: c.ends.map((e) => ({
              end: e.end,
              port: e.hidden
                ? "Hidden"
                : [e.device_name, e.port].filter(Boolean).join(" · "),
            })),
          },
        ])
      ),
    [paths]
  )

  const [view] = useState(() => new ViewControl())
  useViewKey(
    "l",
    () => setLidsShown(!lidsShown),
    () => view.over
  )
  useViewKey(
    "k",
    () => setCables(!cables),
    () => view.over && !only
  )
  const openPartMenu = (at: PartMarkerAt) => {
    view.claim(true)
    setPartMenu(at)
  }
  const clearMarks = () => {
    const marked = !!picked || !!ways.store.selected
    setPicked(null)
    ways.store.select(null)
    return marked
  }
  useEscapeLadder(
    { clear: clearMarks },
    view,
    !!picked || !!ways.store.selected
  )

  const look = (v: ObjectView) => {
    const vp = viewpoint(v, doorOpen)
    flyToRef.current = {
      target: new THREE.Vector3(...vp.target),
      position: new THREE.Vector3(...vp.position),
    }
    // A DOM button and a demand frameloop: kick the frame the rig needs.
    invalidateRef.current?.()
  }
  const named = { id: cabinet.id, name: cabinet.name }

  return (
    <div>
      <div
        data-part="plate-toolbar"
        className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2"
      >
        {lead}
        {supported && (
          <>
            {!doorless && (
              <BarButton
                onClick={() => {
                  // A shut door hides what was picked inside: let go of it.
                  if (doorOpen) clearMarks()
                  setDoorOpen(!doorOpen)
                }}
              >
                {doorOpen ? <DoorClosed /> : <DoorOpen />}
                {doorOpen ? "Close door" : "Open door"}
              </BarButton>
            )}
            <div className="flex items-center gap-1">
              <BarButton onClick={() => look("front")}>Front</BarButton>
              <BarButton onClick={() => look("rear")}>Rear</BarButton>
            </div>
            <PortsToggle />
            {!only && (
              <CabinetDisplayMenu cables={cables} onCables={setCables} />
            )}
            <BarButton
              onClick={() =>
                downloadStagePng(captureRef.current, `${cabinet.name}-3d.png`)
              }
            >
              <Camera /> PNG
            </BarButton>
          </>
        )}
      </div>
      <div
        data-part="scene"
        className="relative aspect-[4/3] max-h-[28rem] w-full"
        onPointerDown={card.onPointerDown}
      >
        {supported ? (
          <>
            <Stage
              quality={quality}
              camera={{ position: start.position, far: dist * 10 + 10 }}
              lights={objectLights(size)}
              controls={{
                target: start.target,
                maxDistance: dist * 3,
                requestRef: flyToRef,
                keyboard: false,
                view,
              }}
              stamp={`${doorOpen}|${picked?.deviceId}|${picked?.port?.marker}`}
              invalidateRef={invalidateRef}
              captureRef={captureRef}
              onPointerMissed={clearMarks}
            >
              <CablesOffContext.Provider value={!cables}>
                <CabinetMesh
                  plan={SOLO_PLAN}
                  tile={tile}
                  selected={false}
                  nameplate={false}
                  doorOpen={doorOpen || doorless}
                  doorless={doorless}
                  only={only}
                  selectedDeviceId={picked?.deviceId ?? null}
                  selectedPort={
                    picked?.port
                      ? {
                          deviceId: picked.deviceId,
                          marker: picked.port.marker,
                        }
                      : null
                  }
                  markReserved
                  portLabelSource={portLabelsShown ? faceplatePortLabels : ""}
                  portLabelColor={faceplatePortLabelColor}
                  onSelect={clearMarks}
                  onFlyTo={() => look("front")}
                  onSelectDevice={(_, deviceId) => setPicked({ deviceId })}
                  onHoverDevice={hoverDevice}
                  onSelectPort={(_, deviceId, marker) =>
                    setPicked({
                      deviceId,
                      port: { marker: marker.name, kind: marker.kind },
                    })
                  }
                  onSelectModelPort={(_, deviceId, pk) =>
                    setPicked({
                      deviceId,
                      port: {
                        marker: pk.port.marker,
                        kind: pk.port.kind ?? "interface",
                        side: "model",
                      },
                    })
                  }
                  onHoverPort={hoverPort}
                  onLegend={onLegend}
                  onDeviceMenu={(dev, target, at) => {
                    setPartMenu(null)
                    view.claim(deviceMenus.open(dev, target, at))
                  }}
                  onPortMenu={
                    canSetStatus
                      ? (_, deviceId, marker, at) =>
                          openPartMenu({
                            ...at,
                            deviceId,
                            marker: marker.name,
                            side: "front",
                          })
                      : undefined
                  }
                />
              </CablesOffContext.Provider>
              <TraceHighlight />
              <ShadowFloor size={size * 6} />
            </Stage>
            <ViewButtons onReset={() => look("angle")} besideBar />
            <CabinetDeviceHoverHud
              store={hover}
              cabinetOf={() => named}
              hidden={!!picked}
            />
            <CabinetPortHoverHud
              store={portHover}
              cabinetOf={() => named}
              hidden={!!picked}
              showReserved
            />
            {picked &&
              (picked.port ? (
                <CabinetPortHud
                  cabinet={named}
                  port={{
                    tileId: cabinet.id,
                    deviceId: picked.deviceId,
                    marker: picked.port.marker,
                    kind: picked.port.kind,
                    side: picked.port.side,
                  }}
                  showReserved
                  className={CARD_PLACE[card.place]}
                />
              ) : (
                <CabinetDeviceHud
                  cabinet={named}
                  deviceId={picked.deviceId}
                  pinned
                  className={CARD_PLACE[card.place]}
                />
              ))}
            <PickedWayCard
              store={ways.store}
              ways={NO_WAYS}
              links={links}
              className="right-2 bottom-2"
              trace={
                <>
                  <TraceControls store={ways.trace} className="mt-1.5" />
                  <TraceHopLabel store={ways.trace} />
                </>
              }
            />
            <ViewMenu view={view}>
              <PartMarkerMenu
                menu={partMenu}
                onClose={() => setPartMenu(null)}
              />
              {deviceMenus.menus}
            </ViewMenu>
          </>
        ) : (
          <NoWebGL />
        )}
      </div>
      {/* The key to what the ports draw - under the view, as the rack's
          3D view and the 2D plate keep theirs. */}
      {supported && doorOpen && !legendIsEmpty(legend) && (
        <FaceplateLegend
          className="mt-3"
          // SNMP's red only where a port it says is down is drawn.
          observed={legend.states.has("down")}
          content={legend}
        />
      )}
    </div>
  )
}
