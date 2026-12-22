import { describe, expect, it } from "vitest"

import type { BusinessHours } from "@/lib/api"
import { joinNights, splitNights } from "@/lib/nights"

const both = (form: BusinessHours, stored: BusinessHours) => {
  expect(splitNights(form)).toEqual(stored)
  expect(joinNights(stored)).toEqual(form)
}

describe("nights", () => {
  it("is one line in the form and two days in store", () => {
    both(
      { "0": [["22:00", "06:00"]] },
      { "0": [["22:00", "24:00"]], "1": [["00:00", "06:00"]] }
    )
  })
  it("goes from Sunday to Monday, and through a week", () => {
    both(
      { "6": [["22:00", "06:00"]] },
      { "0": [["00:00", "06:00"]], "6": [["22:00", "24:00"]] }
    )
    const days = ["0", "1", "2", "3", "4", "5", "6"]
    both(
      Object.fromEntries(days.map((d) => [d, [["22:00", "06:00"]]])),
      Object.fromEntries(
        days.map((d) => [
          d,
          [
            ["00:00", "06:00"],
            ["22:00", "24:00"],
          ],
        ])
      )
    )
  })
  it("leaves days, breaks and whole days alone", () => {
    const day: BusinessHours = {
      "0": [
        ["08:00", "12:00"],
        ["13:00", "17:00"],
      ],
      "1": [["00:00", "24:00"]],
      "2": [["00:00", "24:00"]],
    }
    both(day, day)
  })
})
