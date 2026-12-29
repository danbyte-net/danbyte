// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { CableWayStore } from "@/lib/cable-way-store"

import { LoopStore } from "./cable-loops"
import type { DrawnLoop } from "./cable-loops"
import type { CableWaysScene } from "./cable-ways-3d"
import { usePortCable } from "./natural-cables"

type Args = Parameters<typeof usePortCable>[0]

const PORT = {
  deviceId: "d",
  portName: "1",
  portSide: "front",
} as unknown as Args["port"]

async function lit(over: Partial<Args>, loops: LoopStore | null = null) {
  const store = new CableWayStore()
  const setPort = vi.spyOn(store, "setPort")
  const client = new QueryClient()
  client.setQueryData(["device-face-ports", "d"], {
    front: [{ marker: "1", cable_id: "c" }],
    rear: [],
    model: [],
  })
  const args: Args = {
    ways: { store, loops } as unknown as CableWaysScene,
    rack: null,
    port: PORT,
    hidden: false,
    portsFirst: false,
    ...over,
  }
  const Probe = () => {
    usePortCable(args)
    return null
  }
  const root = createRoot(document.createElement("div"))
  await act(async () =>
    root.render(
      <QueryClientProvider client={client}>
        <Probe />
      </QueryClientProvider>
    )
  )
  const now = () => setPort.mock.lastCall?.[0]
  return { now, end: () => act(async () => root.unmount()) }
}

describe("the selected port's cable", () => {
  beforeEach(() => vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true))

  it("is lit only once the view draws it", async () => {
    const loops = new LoopStore()
    const v = await lit({}, loops)
    expect(v.now()).toBeNull()
    await act(async () => loops.set("r", new Map([["c", {} as DrawnLoop]])))
    expect(v.now()).toBe("c")
    await v.end()
  })

  it("is lit in a room that draws every cable, with Cable routes hidden too", async () => {
    const v = await lit({ all: true, hidden: true })
    expect(v.now()).toBe("c")
    await v.end()
  })

  it("is not lit where cables are off", async () => {
    const v = await lit({})
    expect(v.now()).toBeNull()
    await v.end()
  })
})
