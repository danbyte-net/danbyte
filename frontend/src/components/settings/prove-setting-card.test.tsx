// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ProveSettingCard } from "./prove-setting-card"

const { apiMock, now } = vi.hoisted(() => ({
  apiMock: vi.fn(),
  now: { ask: "always", minutes: 5, may_change: true, method: "password" },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
// Radix's select needs a real browser; what is chosen is under test here.
vi.mock("@/components/forms", async (orig) => ({
  ...(await orig<object>()),
  FormSelect: ({
    value,
    onChange,
    options,
    disabled,
  }: {
    value: string
    onChange: (v: string) => void
    options: { value: string; label: string }[]
    disabled?: boolean
  }) => (
    <select
      aria-label="Ask"
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
    >
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  ),
}))

const show = async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ProveSettingCard />
    </QueryClientProvider>
  )
  return screen.findByLabelText("Ask")
}
const save = () =>
  fireEvent.click(screen.getByRole("button", { name: /^Save/ }))
const puts = () =>
  apiMock.mock.calls
    .map((c) => c[1] as RequestInit | undefined)
    .filter((i) => i?.method === "PUT")
    .map((i) => JSON.parse(String(i!.body)) as unknown)

beforeEach(() => {
  Object.assign(now, { ask: "always", minutes: 5, may_change: true })
  apiMock.mockReset()
  apiMock.mockImplementation(async () => ({ ...now }))
})
afterEach(() => cleanup())

describe("Prove it's you, as a setting", () => {
  it("takes a second look to ask less", async () => {
    fireEvent.change(await show(), { target: { value: "off" } })
    save()
    expect(
      await screen.findByText(/see and use stored passwords without a password/)
    ).toBeTruthy()
    expect(puts()).toEqual([])
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }))
    await waitFor(() => expect(puts()).toEqual([{ ask: "off", minutes: 5 }]))
  })

  it("and none to ask more", async () => {
    now.ask = "off"
    fireEvent.change(await show(), { target: { value: "always" } })
    save()
    await waitFor(() => expect(puts()).toEqual([{ ask: "always", minutes: 5 }]))
  })

  it("is only shown to who is no superuser", async () => {
    now.may_change = false
    expect((await show()).hasAttribute("disabled")).toBe(true)
    expect(screen.getByText("Only a superuser can change this.")).toBeTruthy()
    expect(screen.queryByRole("button", { name: /^Save/ })).toBeNull()
  })
})
