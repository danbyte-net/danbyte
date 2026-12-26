// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest"
import { cleanup, render, screen } from "@testing-library/react"

import { SshTerminalCard } from "@/components/settings/security-cards"

const { data } = vi.hoisted(() => {
  const now: Record<string, unknown> = {}
  return { data: now }
})
vi.mock("@/components/settings/use-deployment-settings", () => ({
  useDeploymentSettings: () => ({ data, save: { mutate: vi.fn() } }),
}))
vi.mock("@/components/open-terminals", () => ({
  OpenTerminals: () => <p>the list</p>,
}))
afterEach(cleanup)

const show = (on: boolean, locked: boolean) => {
  Object.assign(data, {
    ssh_terminal_enabled: on,
    ssh_terminal_locked: locked,
  })
  render(<SshTerminalCard />)
  return screen.getByRole<HTMLButtonElement>("checkbox", {
    name: /Allow the SSH terminal/,
  })
}

it("is off and locked when the server forbids the terminal", () => {
  const box = show(false, true)
  expect(box.disabled).toBe(true)
  expect(box.getAttribute("aria-checked")).toBe("false")
  expect(screen.getByText("Turned off on the server (.env)")).toBeTruthy()
  expect(screen.queryByLabelText("Terminals per user")).toBeNull()
  expect(screen.queryByText("the list")).toBeNull()
})

it("can be changed otherwise", () => {
  const box = show(true, false)
  expect(box.disabled).toBe(false)
  expect(screen.queryByText("Turned off on the server (.env)")).toBeNull()
  expect(screen.getByText("the list")).toBeTruthy()
})
