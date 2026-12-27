// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, expect, it, vi } from "vitest"

import type { AutomationTarget } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import { AutomationTargetForm } from "./automation-target-form"

const { save } = vi.hoisted(() => ({
  save: vi.fn(() => Promise.resolve({ name: "ci" })),
}))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock("@/lib/save-object", async (orig) => ({
  ...(await orig<object>()),
  useSaveObject: () => save,
  usePlanTarget: () => null,
}))

vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)

const LABEL = "Accept the old signature"
const target = {
  id: "t1",
  name: "ci",
  kind: "webhook",
  enabled: true,
  base_url: "https://ci.example/hook",
  script: null,
  job_template_id: "",
  token_set: true,
  accept_old_signature: true,
  old_signature_at: null,
  ssl_verify: true,
  extra_vars: {},
  auto_on_change: false,
  drift_check: false,
  object_types: ["device"],
} as unknown as AutomationTarget

const show = (t?: AutomationTarget) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <AutomationTargetForm target={t} onSaved={vi.fn()} onCancel={vi.fn()} />
      </TooltipProvider>
    </QueryClientProvider>
  )

afterEach(() => {
  cleanup()
  save.mockClear()
})

it("turns the old signature off", async () => {
  show(target)
  expect(screen.getByText(/Change your runner/)).toBeTruthy()
  fireEvent.click(screen.getByText(LABEL))
  expect(screen.queryByText(/Change your runner/)).toBeNull()
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
  await vi.waitFor(() => expect(save).toHaveBeenCalled())
  expect(save).toHaveBeenCalledWith(
    expect.objectContaining({
      payload: expect.objectContaining({ accept_old_signature: false }),
    })
  )
})

it("has it only for a webhook with a secret that exists", () => {
  show()
  expect(screen.queryByText(LABEL)).toBeNull()
  cleanup()
  show({ ...target, token_set: false })
  expect(screen.queryByText(LABEL)).toBeNull()
  cleanup()
  show({ ...target, kind: "awx" })
  expect(screen.queryByText(LABEL)).toBeNull()
})
