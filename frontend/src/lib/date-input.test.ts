import { describe, expect, it } from "vitest"

import {
  momentsOf,
  moveTo,
  pairError,
  readDate,
  readDateTime,
  readTime,
  wallOf,
  writeTime,
  writeWall,
} from "@/lib/date-input"
import type { DateFormat, DateTimeSettings } from "@/lib/api"

const CPH = "Europe/Copenhagen"
const settings = (
  date_format: DateFormat = "YYYY-MM-DD",
  time_style: "24h" | "12h" = "24h"
): DateTimeSettings => ({ date_format, time_style, timezone: CPH })
const TODAY = "2026-12-23"

describe("readTime", () => {
  it.each([
    ["23:00", "23:00"],
    ["2300", "23:00"],
    ["930", "09:30"],
    ["9", "09:00"],
    ["23.07", "23:07"],
    ["11pm", "23:00"],
    ["11 PM", "23:00"],
    ["11:30 p.m.", "23:30"],
    ["12:04 PM", "12:04"],
    ["12am", "00:00"],
    ["23:00:15", "23:00"],
  ])("reads %s", (text, time) => expect(readTime(text)).toBe(time))
  it.each(["", "24:00", "25", "13pm", "23:60", "11m", "soon", "12345"])(
    "does not guess at %j",
    (text) => expect(readTime(text)).toBeNull()
  )
})

describe("readDate", () => {
  it("reads the person's order, any separator", () => {
    expect(readDate("04/05/2026", "DD/MM/YYYY", TODAY)).toBe("2026-05-04")
    expect(readDate("4.5.2026", "MM/DD/YYYY", TODAY)).toBe("2026-04-05")
    expect(readDate("2026/5/4", "MM/DD/YYYY", TODAY)).toBe("2026-05-04")
  })
  it("reads names and words", () => {
    expect(readDate("23 Dec 2026", "YYYY-MM-DD", TODAY)).toBe("2026-12-23")
    expect(readDate("December 23, 2026", "YYYY-MM-DD", TODAY)).toBe(
      "2026-12-23"
    )
    expect(readDate("Tomorrow", "YYYY-MM-DD", TODAY)).toBe("2026-12-24")
  })
  it.each(["12/23/2026", "2026-02-30", "23.12", "decade 1 2026", ""])(
    "does not guess at %j",
    (text) => expect(readDate(text, "DD/MM/YYYY", TODAY)).toBeNull()
  )
})

describe("readDateTime", () => {
  const read = (text: string, more = {}) =>
    readDateTime(text, { settings: settings(), today: TODAY, ...more })
  it.each([
    ["2026-12-24 22:00", "2026-12-24", "22:00"],
    ["2026-12-24T22:00", "2026-12-24", "22:00"],
    ["tomorrow 22:00", "2026-12-24", "22:00"],
    ["tomorrow at 10 pm", "2026-12-24", "22:00"],
    ["22:00 tomorrow", "2026-12-24", "22:00"],
    ["24 Dec 2026 2200", "2026-12-24", "22:00"],
    ["2300", TODAY, "23:00"],
  ])("reads %s", (text, date, time) =>
    expect(read(text)).toEqual({ date, time })
  )
  it("reads what the browser's field showed", () =>
    expect(
      readDateTime("12/23/2026 12:04 PM", {
        settings: settings("MM/DD/YYYY", "12h"),
        today: TODAY,
      })
    ).toEqual({ date: "2026-12-23", time: "12:04" }))
  it("keeps the day or the time it has", () => {
    expect(read("23:00", { day: "2027-01-02" })).toEqual({
      date: "2027-01-02",
      time: "23:00",
    })
    expect(read("2027-01-02", { time: "08:00" })).toEqual({
      date: "2027-01-02",
      time: "08:00",
    })
  })
  it("takes a moment with its own offset", () => {
    expect(read("2026-12-23T22:00:00Z")).toEqual({
      at: "2026-12-23T22:00:00.000Z",
    })
    expect(read("2026-12-23 22:00 +0100")).toEqual({
      at: "2026-12-23T21:00:00.000Z",
    })
  })
  it("asks for the time instead of making one up", () =>
    expect(read("2026-12-24")).toBe("no-time"))
  it.each(["23.12", "next week", "2026-12-24 25:00"])(
    "does not guess at %j",
    (text) => expect(read(text)).toBeNull()
  )
  it("reads back everything it writes", () => {
    const wall = { date: "2026-03-04", time: "00:05" }
    for (const format of [
      "YYYY-MM-DD",
      "DD.MM.YYYY",
      "DD/MM/YYYY",
      "MM/DD/YYYY",
      "DD MMM YYYY",
    ] as const)
      for (const style of ["24h", "12h"] as const) {
        const s = settings(format, style)
        expect(
          readDateTime(writeWall(wall, s), { settings: s, today: TODAY })
        ).toEqual(wall)
      }
  })
})

describe("zones", () => {
  it("goes there and back", () => {
    expect(momentsOf({ date: "2026-12-23", time: "23:00" }, CPH)).toEqual([
      "2026-12-23T22:00:00.000Z",
    ])
    expect(wallOf("2026-12-23T23:30:00Z", CPH)).toEqual({
      date: "2026-12-24",
      time: "00:30",
    })
    expect(wallOf("2026-06-01T00:00:00Z", "Asia/Kathmandu")).toEqual({
      date: "2026-06-01",
      time: "05:45",
    })
  })
  it("knows the hour the clocks skip and the hour they repeat", () => {
    expect(momentsOf({ date: "2026-03-29", time: "02:30" }, CPH)).toEqual([])
    expect(momentsOf({ date: "2026-03-29", time: "03:00" }, CPH)).toEqual([
      "2026-03-29T01:00:00.000Z",
    ])
    expect(momentsOf({ date: "2026-10-25", time: "02:30" }, CPH)).toEqual([
      "2026-10-25T00:30:00.000Z",
      "2026-10-25T01:30:00.000Z",
    ])
  })
})

describe("pairs", () => {
  it("moves the end along by the same length", () => {
    expect(moveTo("date", "2026-01-30", "2026-02-02", "2026-03-01")).toBe(
      "2026-03-04"
    )
    expect(moveTo("time", "08:00", "12:00", "09:30")).toBe("13:30")
    expect(moveTo("time", "20:00", "23:00", "22:00")).toBe("23:00")
    // Four real hours over the night the clocks go forward.
    expect(
      moveTo(
        "datetime",
        "2026-03-28T21:00:00Z",
        "2026-03-29T01:00:00Z",
        "2026-03-28T22:00:00Z"
      )
    ).toBe("2026-03-29T02:00:00.000Z")
  })
  it("leaves an empty end, and one before the start, where it is", () => {
    expect(moveTo("date", "2026-01-01", "", "2026-02-01")).toBe("")
    expect(moveTo("date", "2026-01-05", "2026-01-01", "2026-02-01")).toBe(
      "2026-01-01"
    )
  })
  it("says what is wrong", () => {
    expect(pairError("date", "2026-01-02", "2026-01-01")).toMatch(/before/)
    expect(pairError("date", "2026-01-02", "2026-01-02")).toBe("")
    expect(
      pairError("datetime", "2026-01-02T10:00:00Z", "2026-01-02T10:00:00.000Z")
    ).toMatch(/when it starts/)
    expect(pairError("time", "09:00", "")).toBe("")
  })
})

it("writes both clocks", () => {
  expect(writeTime("00:05", "12h")).toBe("12:05 AM")
  expect(writeTime("13:00:00", "12h")).toBe("1:00 PM")
  expect(writeTime("24:00", "24h")).toBe("24:00")
})
