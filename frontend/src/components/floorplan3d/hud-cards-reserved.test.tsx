// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import { PortHud } from "./hud-cards"

vi.mock("@/lib/use-me", () => ({ useMe: () => ({ canDo: () => false }) }))

afterEach(cleanup)

const port = {
  marker: "Gi1/0/6",
  name: "GigabitEthernet1/0/6",
  kind: "interface",
  id: "p6",
  connected: false,
  cable_state: "reserved",
  cable_id: null,
  enabled: true,
  speed: "",
  type: "",
  status: null,
  module: null,
  drift: null,
  reservation: {
    id: "r1",
    claimed_by: "mia",
    note: "Camera at the gate",
    created_at: "2026-12-29T10:00:00Z",
  },
}

function card(over = {}) {
  const qc = new QueryClient({
    defaultOptions: { queries: { staleTime: 9e9 } },
  })
  qc.setQueryData(["device-face-ports", "d1"], {
    front: [{ ...port, ...over }],
    rear: [],
  })
  render(
    <QueryClientProvider client={qc}>
      <PortHud
        device={{ id: "d1", name: "SW1" }}
        position="R1 · U8"
        selection={{ portName: "Gi1/0/6", portSide: "front" } as never}
        showReserved
        preview
      />
    </QueryClientProvider>
  )
}

it("shows the note of a reserved port and who has it", () => {
  card()
  expect(screen.getByText("Camera at the gate")).toBeTruthy()
  expect(screen.getByText("mia")).toBeTruthy()
})

it("leaves out what a reservation doesn't have", () => {
  card({ reservation: { ...port.reservation, note: "" } })
  expect(screen.queryByText("Note")).toBeNull()
  expect(screen.getByText("Reserved by")).toBeTruthy()
})
