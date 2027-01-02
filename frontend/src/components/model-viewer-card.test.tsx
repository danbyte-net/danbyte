// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import { afterEach, describe, expect, it, vi } from "vitest"

import { TooltipProvider } from "@/components/ui/tooltip"

import type { DeviceFloorPose } from "@/lib/api"
import { setPortsOutlined } from "@/lib/ports-outlined"
import { STACK_VIEW_KEY } from "@/lib/stack-view"

import { ModelViewerCard } from "./model-viewer-card"

// The Overview's "3D model" card: the toolbar drives the viewer (a WebGL
// canvas, stood in for here), and the right column exists only with a model.

vi.mock("@/components/floorplan3d/model-viewer", () => ({
  default: (p: {
    model: { url: string }
    deviceId?: string | null
    markers?: boolean
    outlineAll?: boolean
    stackView?: boolean
    showMounted?: boolean
    view?: { preset: string }
    openView?: string | null
    pickBay?: string | null
  }) => (
    <div
      data-testid="model-viewer"
      data-url={p.model.url}
      data-device={p.deviceId ?? ""}
      data-markers={String(p.markers)}
      data-outline={String(!!p.outlineAll)}
      data-mounted={String(!!p.showMounted)}
      data-stack={String(!!p.stackView)}
      data-view={p.view?.preset}
      data-open={p.openView ?? ""}
      data-bay={p.pickBay ?? ""}
    />
  ),
}))

afterEach(() => {
  cleanup()
  setPortsOutlined(false)
})

function mount(node: React.ReactNode) {
  const root = createRootRoute({ component: () => <Outlet /> })
  const page = createRoute({
    getParentRoute: () => root,
    path: "/devices/$id",
    component: () => <>{node}</>,
  })
  const router = createRouter({
    routeTree: root.addChildren([page]),
    history: createMemoryHistory({ initialEntries: ["/devices/d1"] }),
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>
  )
}

const MODEL = {
  url: "/api/devices/d1/model/?v=1",
  fit: "auto" as const,
  up: "y" as const,
  front: "+z" as const,
}

describe("ModelViewerCard", () => {
  it("draws the device's model with its port markers and a source", async () => {
    mount(
      <ModelViewerCard
        source={{ model: MODEL, deviceId: "d1" }}
        sourceLabel="From type"
      />
    )
    const viewer = await screen.findByTestId("model-viewer")
    expect(viewer.dataset.url).toBe(MODEL.url)
    expect(viewer.dataset.device).toBe("d1")
    // Markers always draw (pickable); quiet until Ports outlines them all.
    expect(viewer.dataset.markers).not.toBe("false")
    expect(viewer.dataset.outline).toBe("false")
    // A face, straight on, first.
    expect(viewer.dataset.view).toBe("front")
    expect(screen.getByText("3D model")).toBeTruthy()
    expect(screen.getByText("From type")).toBeTruthy()
  })

  it("turns the camera and the port outlines from its toolbar", async () => {
    mount(<ModelViewerCard source={{ model: MODEL, deviceId: "d1" }} />)
    const viewer = await screen.findByTestId("model-viewer")
    fireEvent.click(screen.getByRole("button", { name: "Rear" }))
    expect(viewer.dataset.view).toBe("rear")
    fireEvent.click(screen.getByRole("button", { name: "Top" }))
    expect(viewer.dataset.view).toBe("top")
    // Reset view re-frames the view it is on.
    fireEvent.click(screen.getByRole("button", { name: "Reset view" }))
    expect(viewer.dataset.view).toBe("top")
    fireEvent.click(screen.getByRole("button", { name: "3D" }))
    expect(viewer.dataset.view).toBe("iso")
    const ports = screen.getByRole("button", { name: "Ports" })
    fireEvent.click(ports)
    expect(viewer.dataset.outline).toBe("true")
    expect(viewer.dataset.markers).not.toBe("false")
    fireEvent.click(ports)
    expect(viewer.dataset.outline).toBe("false")
    expect(screen.getByRole("button", { name: "Fullscreen" })).toBeTruthy()
  })

  it("offers Stack on a stack member and remembers it", async () => {
    mount(<ModelViewerCard source={{ model: MODEL, deviceId: "d1" }} />)
    await screen.findByTestId("model-viewer")
    expect(screen.queryByRole("button", { name: "Stack" })).toBeNull()
    cleanup()
    mount(
      <ModelViewerCard
        source={{ model: MODEL, deviceId: "d1", stackId: "vc1" }}
      />
    )
    const viewer = await screen.findByTestId("model-viewer")
    expect(viewer.dataset.stack).toBe("false")
    fireEvent.click(screen.getByRole("button", { name: "Stack" }))
    expect(viewer.dataset.stack).toBe("true")
    expect(window.localStorage.getItem(STACK_VIEW_KEY)).toBe("1")
    // The stack cables' Show / Ghost / Hide.
    fireEvent.click(screen.getByRole("button", { name: "Display" }))
    expect(await screen.findByLabelText("Stack cables")).toBeTruthy()
    fireEvent.keyDown(document.activeElement ?? document.body, {
      key: "Escape",
    })
    fireEvent.click(screen.getByRole("button", { name: "Stack" }))
    expect(viewer.dataset.stack).toBe("false")
  })

  it("draws a mounted device on its wall only when asked to", async () => {
    const pose = { mount: "wall" } as DeviceFloorPose
    mount(<ModelViewerCard source={{ model: MODEL, deviceId: "d1", pose }} />)
    const viewer = await screen.findByTestId("model-viewer")
    expect(viewer.dataset.mounted).toBe("false")
    fireEvent.click(screen.getByRole("button", { name: "Display" }))
    fireEvent.click(await screen.findByLabelText("Show mounted"))
    expect(viewer.dataset.mounted).toBe("true")
    // The sides show the device alone.
    expect(viewer.dataset.view).toBe("iso")
    fireEvent.click(screen.getByLabelText("Show mounted"))
    expect(viewer.dataset.mounted).toBe("false")
  })

  it("greys Show mounted out for a device that stands", async () => {
    mount(<ModelViewerCard source={{ model: MODEL, deviceId: "d1" }} />)
    await screen.findByTestId("model-viewer")
    fireEvent.click(screen.getByRole("button", { name: "Display" }))
    const row = await screen.findByRole("group", { name: "Show mounted" })
    expect(row.querySelector("button[role=switch]:disabled")).toBeTruthy()
  })

  it("offers no Ports toggle for a type with nothing mapped", async () => {
    mount(<ModelViewerCard source={{ model: MODEL, templatePorts: null }} />)
    await screen.findByTestId("model-viewer")
    expect(screen.queryByRole("button", { name: "Ports" })).toBeNull()
  })
})

describe("views with parts that move", () => {
  const view = (id: string, name: string) => ({
    id,
    name,
    camera: "front" as const,
    move: [{ part: "Lid", slide: 100 }],
  })
  const TWO = [view("mid-bay", "Mid bay"), view("lid", "Lid")]
  const viewer = () => screen.findByTestId("model-viewer")

  it("adds nothing to a model without them", async () => {
    mount(<ModelViewerCard source={{ model: MODEL }} />)
    await viewer()
    expect(screen.queryByRole("status")).toBeNull()
    expect(screen.queryByText("Views")).toBeNull()
  })

  it("opens one, reads it out, and closes on a side", async () => {
    mount(<ModelViewerCard source={{ model: { ...MODEL, views: TWO } }} />)
    const v = await viewer()
    const mid = screen.getByRole("button", { name: "Mid bay" })
    fireEvent.click(mid)
    expect(v.dataset.open).toBe("mid-bay")
    expect(mid.getAttribute("aria-pressed")).toBe("true")
    expect(
      screen.getByRole("button", { name: "Front" }).getAttribute("aria-pressed")
    ).toBe("false")
    expect(screen.getByRole("status").textContent).toBe("Mid bay, open")
    fireEvent.click(screen.getByRole("button", { name: "Front" }))
    expect(v.dataset.open).toBe("")
    expect(v.dataset.view).toBe("front")
    expect(screen.getByRole("status").textContent).toBe("Mid bay, closed")
  })

  it("closes on the same view again, into the 3D view", async () => {
    mount(<ModelViewerCard source={{ model: { ...MODEL, views: TWO } }} />)
    const v = await viewer()
    fireEvent.click(screen.getByRole("button", { name: "Lid" }))
    fireEvent.click(screen.getByRole("button", { name: "Reset view" }))
    expect(v.dataset.open).toBe("lid")
    fireEvent.click(screen.getByRole("button", { name: "Lid" }))
    expect(v.dataset.open).toBe("")
    expect(v.dataset.view).toBe("iso")
  })

  it("puts more than three in a menu", async () => {
    const four = [...TWO, view("fans", "Fans"), view("psu", "Power")]
    mount(<ModelViewerCard source={{ model: { ...MODEL, views: four } }} />)
    const v = await viewer()
    expect(screen.queryByRole("button", { name: "Mid bay" })).toBeNull()
    fireEvent.pointerDown(screen.getByRole("button", { name: "Views" }), {
      button: 0,
      ctrlKey: false,
    })
    fireEvent.click(
      await screen.findByRole("menuitemcheckbox", { name: "Fans" })
    )
    expect(v.dataset.open).toBe("fans")
  })

  it("follows the page's address, and ignores a view it doesn't have", async () => {
    const onOpenView = vi.fn()
    const props = { source: { model: { ...MODEL, views: TWO } }, onOpenView }
    mount(<ModelViewerCard {...props} openView="lid" pickBay="Drive 12" />)
    const v = await viewer()
    expect(v.dataset.open).toBe("lid")
    expect(v.dataset.bay).toBe("Drive 12")
    fireEvent.click(screen.getByRole("button", { name: "Mid bay" }))
    expect(onOpenView).toHaveBeenLastCalledWith("mid-bay")
    fireEvent.click(screen.getByRole("button", { name: "Rear" }))
    expect(onOpenView).toHaveBeenLastCalledWith(null)
    cleanup()
    mount(<ModelViewerCard {...props} openView="gone" pickBay="Drive 12" />)
    const w = await viewer()
    expect(w.dataset.open).toBe("")
    expect(w.dataset.bay).toBe("")
  })
})
