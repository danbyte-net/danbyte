// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, expect, it, vi } from "vitest"

import { api } from "@/lib/api"

import { WelcomeStep } from "./step-welcome"

vi.mock("@/lib/api", () => ({ api: vi.fn() }))
vi.mock("@/components/theme-provider", () => ({
  useTheme: () => ({ mode: "dark", setMode: vi.fn() }),
}))

afterEach(cleanup)

it("offers both menus with a drawing, and saves the one picked", async () => {
  let saved = "standard"
  vi.mocked(api).mockImplementation((_url, init) => {
    if (init?.body)
      saved = (JSON.parse(init.body as string) as { menu_style: string })
        .menu_style
    return Promise.resolve({
      values: { menu_style: saved },
      defaults: {},
      user_set: [],
    })
  })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <WelcomeStep />
    </QueryClientProvider>
  )
  const side = screen.getByRole("radio", { name: /Side panel/ })
  const standard = screen.getByRole("radio", { name: /Standard/ })
  expect(standard.getAttribute("aria-checked")).toBe("true")
  expect(side.querySelector("svg[viewBox='0 0 240 124']")).toBeTruthy()
  fireEvent.click(side)
  await vi.waitFor(() => expect(side.getAttribute("aria-checked")).toBe("true"))
  expect(saved).toBe("side")
})
