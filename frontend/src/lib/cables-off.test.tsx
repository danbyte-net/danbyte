// @vitest-environment jsdom
import type { ReactNode } from "react"
import { renderHook } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import { setCableWaysMode } from "./cable-ways-pref"
import { CablesOffContext, useDrawnStacksMode } from "./cables-off"
import { setPortsOutlined, useDrawnCableWays } from "./ports-outlined"
import { setStacksMode } from "./stacks-pref"

const off = ({ children }: { children: ReactNode }) => (
  <CablesOffContext.Provider value>{children}</CablesOffContext.Provider>
)

afterEach(() => {
  setCableWaysMode("show")
  setStacksMode("show")
  setPortsOutlined(false)
})

describe("the room's Cables switch", () => {
  it("off hides the cables in the racks and the stack cables too", () => {
    setPortsOutlined(true)
    setStacksMode("ghost")
    expect(renderHook(useDrawnCableWays, { wrapper: off }).result.current).toBe(
      "hide"
    )
    expect(
      renderHook(useDrawnStacksMode, { wrapper: off }).result.current
    ).toBe("hide")
  })

  it("on, they are as the viewer chose", () => {
    setCableWaysMode("ghost")
    setStacksMode("ghost")
    expect(renderHook(useDrawnCableWays).result.current).toBe("ghost")
    expect(renderHook(useDrawnStacksMode).result.current).toBe("ghost")
  })
})
