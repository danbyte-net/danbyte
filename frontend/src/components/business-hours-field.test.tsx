// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { BusinessHoursField } from "@/components/business-hours-field"

afterEach(cleanup)
vi.stubGlobal(
  "fetch",
  vi.fn(() => new Promise(() => {}))
)

describe("BusinessHoursField", () => {
  it("shows a night on the day it starts", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <BusinessHoursField
          label="Hours"
          value={{ "0": [["22:00", "24:00"]], "1": [["00:00", "06:00"]] }}
          tz="UTC"
          onChange={() => {}}
          onTzChange={() => {}}
        />
      </QueryClientProvider>
    )
    const at = (name: string) =>
      screen.getByRole<HTMLInputElement>("textbox", { name }).value
    expect([at("Mon from"), at("Mon to")]).toEqual(["22:00", "06:00"])
    expect(screen.queryByRole("textbox", { name: "Tue from" })).toBeNull()
  })
})
