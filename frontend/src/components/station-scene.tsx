import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { ReactNode } from "react"
import { Html } from "@react-three/drei"
import { useQuery } from "@tanstack/react-query"
import { Camera } from "lucide-react"
import * as THREE from "three"

import { api } from "@/lib/api"
import { legendIsEmpty } from "@/lib/faceplate-colors"
import { usePortLabelsShown } from "@/lib/port-labels-pref"
import type { StationPlate } from "@/lib/stations"
import { useMe } from "@/lib/use-me"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { PortsToggle } from "@/components/ports-toggle"
import { ViewButtons } from "@/components/view-buttons"
import { FaceplateLegend } from "@/components/device-faceplate"
import { Loading } from "@/components/loading"
import { BarButton } from "@/components/map-toolbar"
import { useLegendCollector } from "@/components/speed-scale"
import {
  DEVICE_DEPTH_FALLBACK_MM,
  RAIL_DEPTH_MM,
  placeDevices,
} from "@/components/floorplan3d/cabinet-geometry"
import {
  RailDevices,
  useTypeFacts,
} from "@/components/floorplan3d/cabinet-interior"
import type { CabinetModels } from "@/components/floorplan3d/cabinet-interior"
import type { FlyToRequest } from "@/components/floorplan3d/camera-rig"
import { useEscapeLadder } from "@/components/floorplan3d/escape"
import { ViewControl } from "@/components/floorplan3d/view-control"
import { ViewMenu } from "@/components/floorplan3d/view-menu"
import { OBJECT_VIEWS, fitBoxView } from "@/components/floorplan3d/object-view"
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
import { mm, webglSupported } from "@/components/floorplan3d/world"

const NO_MODELS: CabinetModels["devices"] = {}

/**
 * A PLC station by itself in 3D (#570): its modules side by side in slot
 * order on a mounting rail, true to size - for a station that does not hang
 * in one cabinet. Drawn by the cabinet's own code (`RailDevices`), so a
 * module looks as it does behind a cabinet's door: its 3D model, else a
 * plain body with its front photo.
 *
 * Point at a module for `tip`, click it to pick it; `children` lies over the
 * view (the picked module's panel). Lazy: the 3D stack stays in its chunk.
 */
export default function StationScene({
  stationId,
  name,
  plate,
  picked,
  onPick,
  tip,
  children,
}: {
  stationId: string
  name: string
  plate: StationPlate
  picked: string | null
  onPick: (deviceId: string | null) => void
  tip: (deviceId: string) => ReactNode
  children?: ReactNode
}) {
  const supported = useMemo(webglSupported, [])
  const quality = useMemo(storedRenderQuality, [])
  const { factsOf, loading } = useTypeFacts(plate.devices)
  const models = useQuery({
    queryKey: ["station-models", stationId],
    queryFn: () => api<CabinetModels>(`/api/stations/${stationId}/models/`),
    staleTime: 60_000,
    // Without them every module draws as its body.
    retry: false,
  })

  // The rail's back is at the box's back, the deepest module at its front,
  // the whole standing on the origin.
  const rails = useMemo(() => [plate.rail], [plate])
  const { box, frame, placed } = useMemo(() => {
    const depthOf = (typeId: string) => factsOf(typeId)?.depth
    const deepest = Math.max(
      ...plate.devices.map(
        (d) => depthOf(d.device_type?.id ?? "") || DEVICE_DEPTH_FALLBACK_MM
      )
    )
    const size = {
      width: mm(plate.width),
      height: mm(plate.height),
      depth: mm(RAIL_DEPTH_MM[plate.rail.profile] + deepest),
    }
    const at = {
      left: size.width / 2,
      top: size.height,
      front: size.depth / 2,
      width: size.width,
      height: size.height,
    }
    return {
      box: size,
      frame: at,
      placed: placeDevices(at, rails, plate.devices, depthOf),
    }
  }, [plate, rails, factsOf])

  // The view's shape, which the camera's distance is fitted to.
  const panelRef = useRef<HTMLDivElement>(null)
  const [aspect, setAspect] = useState<number | null>(null)
  useEffect(() => {
    const el = panelRef.current
    if (!el) return
    const read = () => {
      if (el.clientHeight > 0) setAspect(el.clientWidth / el.clientHeight)
    }
    read()
    const observer = new ResizeObserver(read)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  const viewpoint = (v: ObjectView) => {
    const { yaw, pitch } = OBJECT_VIEWS[v]
    return fitBoxView(box, yaw, pitch, aspect ?? 2)
  }
  const start = viewpoint("angle")

  const flyToRef = useRef<FlyToRequest | null>(null)
  const invalidateRef = useRef<(() => void) | null>(null)
  const captureRef = useRef<StageCapture | null>(null)
  const [view] = useState(() => new ViewControl())
  useEscapeLadder(
    {
      clear: () => {
        if (picked) onPick(null)
        return !!picked
      },
    },
    view,
    !!picked
  )
  const look = (v: ObjectView) => {
    const vp = viewpoint(v)
    flyToRef.current = {
      target: new THREE.Vector3(...vp.target),
      position: new THREE.Vector3(...vp.position),
    }
    // A DOM button and a demand frameloop: kick the frame the rig needs.
    invalidateRef.current?.()
  }

  // Over a module, or over a port on it: the ports let the module go when
  // the pointer reaches them, so both are kept.
  const [over, setOver] = useState<string | null>(null)
  const [overPort, setOverPort] = useState<string | null>(null)
  const hoverDevice = useCallback(
    (id: string, on: boolean) =>
      setOver((was) => (on ? id : was === id ? null : was)),
    []
  )
  const hoverPort = useCallback(
    (id: string, _marker: unknown, on: boolean) =>
      setOverPort((was) => (on ? id : was === id ? null : was)),
    []
  )
  const at = overPort ?? over
  // The picked module has its panel open.
  const hovered =
    at !== picked ? placed.find((p) => p.device.id === at) : undefined

  const { content: legend, report: onLegend } = useLegendCollector()
  const { faceplatePortLabels, faceplatePortLabelColor } = useMe()
  const portLabelsShown = usePortLabelsShown()
  const ready = aspect != null && !loading && !models.isPending

  return (
    <div>
      {supported && (
        <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2">
          <div className="flex items-center gap-1">
            <BarButton onClick={() => look("front")}>Front</BarButton>
            <BarButton onClick={() => look("rear")}>Rear</BarButton>
          </div>
          <PortsToggle />
          <BarButton
            className="ml-auto"
            onClick={() =>
              downloadStagePng(captureRef.current, `${name}-3d.png`)
            }
          >
            <Camera /> PNG
          </BarButton>
        </div>
      )}
      <div
        ref={panelRef}
        data-part="scene"
        className="relative aspect-[4/3] max-h-[28rem] w-full"
      >
        {!supported ? (
          <NoWebGL />
        ) : !ready ? (
          <Loading className="h-full" />
        ) : (
          <Stage
            // A module more or less: a new fit.
            key={`${plate.width}x${plate.height}`}
            quality={quality}
            camera={{ position: start.position, far: start.dist * 10 + 10 }}
            lights={objectLights(Math.max(box.width, box.height, box.depth))}
            controls={{
              target: start.target,
              maxDistance: start.dist * 4,
              requestRef: flyToRef,
              keyboard: false,
              view,
            }}
            stamp={`${picked}|${hovered?.device.id}`}
            invalidateRef={invalidateRef}
            captureRef={captureRef}
            onPointerMissed={() => onPick(null)}
          >
            <RailDevices
              owner={stationId}
              frame={frame}
              rails={rails}
              devices={plate.devices}
              factsOf={factsOf}
              models={models.data?.devices ?? NO_MODELS}
              selectedDeviceId={picked}
              markReserved
              portLabelSource={portLabelsShown ? faceplatePortLabels : ""}
              portLabelColor={faceplatePortLabelColor}
              onSelectDevice={onPick}
              onHoverDevice={hoverDevice}
              onSelectPort={onPick}
              onHoverPort={hoverPort}
              onLegend={onLegend}
            />
            {hovered && (
              <Html
                key={hovered.device.id}
                // The middle of its top front edge.
                position={[
                  hovered.box.center[0],
                  hovered.box.center[1] + hovered.box.size[1] / 2,
                  hovered.box.center[2] - hovered.box.size[2] / 2,
                ]}
                style={{ pointerEvents: "none" }}
              >
                <Tooltip open disableHoverableContent>
                  <TooltipTrigger asChild>
                    <span className="block size-px" />
                  </TooltipTrigger>
                  <TooltipContent
                    variant="panel"
                    side="top"
                    className="pointer-events-none animate-none!"
                    updatePositionStrategy="always"
                  >
                    {tip(hovered.device.id)}
                  </TooltipContent>
                </Tooltip>
              </Html>
            )}
            <ShadowFloor size={Math.max(box.width, box.height) * 6} />
          </Stage>
        )}
        {supported && ready && (
          <ViewButtons onReset={() => look("angle")} resetKey="0" />
        )}
        {children}
        <ViewMenu view={view} />
      </div>
      {supported && !legendIsEmpty(legend) && (
        <FaceplateLegend
          className="mt-3"
          observed={legend.states.has("down")}
          content={legend}
        />
      )}
    </div>
  )
}
