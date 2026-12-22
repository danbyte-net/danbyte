import { describe, expect, it } from "vitest"

import { ioDeviceText, nextIoNumber } from "./io-systems"

describe("nextIoNumber", () => {
  it("is the lowest free number from 1", () => {
    expect(nextIoNumber("profinet", [])).toBe(1)
    expect(nextIoNumber("profinet", [1, 2, 4, null])).toBe(3)
    expect(nextIoNumber("profinet", [0, 2])).toBe(1)
  })

  it("ends at 126 on PROFIBUS only", () => {
    const full = Array.from({ length: 126 }, (_, i) => i + 1)
    expect(nextIoNumber("profibus", full)).toBeNull()
    expect(nextIoNumber("profinet", full)).toBe(127)
  })
})

describe("ioDeviceText", () => {
  it("names the number and the system", () => {
    const io_system = { name: "Line 2" }
    expect(ioDeviceText({ device_number: 3, io_system })).toBe("3 on Line 2")
    expect(ioDeviceText({ device_number: 0, io_system })).toBe("0 on Line 2")
    expect(ioDeviceText({ device_number: null, io_system })).toBe("Line 2")
  })
})
