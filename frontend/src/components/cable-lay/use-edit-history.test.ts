// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { useEditHistory } from "./use-edit-history"

describe("useEditHistory", () => {
  it("undoes and redoes, and a drag is one step", () => {
    const { result } = renderHook(() => useEditHistory(0))
    act(() => result.current.edit(() => 1))
    act(() => result.current.edit((n) => n + 1, "drag"))
    act(() => result.current.edit((n) => n + 1, "drag"))
    expect(result.current.draft).toBe(3)
    act(() => result.current.undo())
    expect(result.current.draft).toBe(1)
    act(() => result.current.redo())
    expect(result.current.draft).toBe(3)
    act(() => result.current.edit((n) => n, "other"))
    expect(result.current.canRedo).toBe(false)
    act(() => result.current.undo())
    act(() => result.current.undo())
    expect(result.current.canUndo).toBe(false)
    expect(result.current.draft).toBe(0)
  })
})
