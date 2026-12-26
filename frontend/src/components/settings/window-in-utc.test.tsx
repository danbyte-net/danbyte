// @vitest-environment jsdom

import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import { formatTime } from "@/lib/datetime"

import { WindowInUtc } from "./window-in-utc"

let timezone = "UTC"
vi.mock("@/lib/datetime", async (real) => ({
  ...(await real<object>()),
  useDateFormat: () => {
    const settings = {
      date_format: "YYYY-MM-DD" as const,
      time_style: "24h" as const,
      timezone,
    }
    return {
      settings,
      formatTime: (v: string) => formatTime(v, settings),
    }
  },
}))
afterEach(cleanup)

it("says what the window is on the reader's own clock", () => {
  timezone = "Asia/Tokyo"
  render(<WindowInUtc from="02:00" to="04:00" />)
  screen.getByText(/In your time zone today: 11:00 to 13:00\./)
})

it("says only UTC when there is nothing to add", () => {
  timezone = "UTC"
  const { container, rerender } = render(
    <WindowInUtc from="02:00" to="04:00" />
  )
  expect(container.textContent).toBe("Days and times are in UTC.")
  timezone = "Asia/Tokyo"
  rerender(<WindowInUtc from="02:00" to="" />)
  expect(container.textContent).toBe("Days and times are in UTC.")
})
