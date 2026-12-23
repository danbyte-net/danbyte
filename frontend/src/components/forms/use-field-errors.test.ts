// @vitest-environment jsdom
import { renderHook } from "@testing-library/react"
import { expect, test } from "vitest"

import { ApiError } from "@/lib/api"
import { useFieldErrors } from "@/components/forms/use-field-errors"

test("a refusal reads as the server's words, without the address", () => {
  const { result } = renderHook(() => useFieldErrors())
  const detail = "Somebody else is saving one of these objects right now."
  const err = new ApiError(
    409,
    { detail, code: "busy" },
    `/api/devices/x/ → 409 ${detail}`
  )
  expect(result.current.handleApiError(err)).toBe(detail)
  expect(result.current.handleApiError(new Error("Offline"))).toBe("Offline")
})
