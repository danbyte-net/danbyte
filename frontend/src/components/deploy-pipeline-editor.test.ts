import { expect, test } from "vitest"

import { waitFor } from "./deploy-pipeline-editor"

test("a step waits for its result when its target becomes AWX", () => {
  expect(waitFor(undefined, "awx")).toEqual({ wait_for_result: true })
  expect(waitFor("webhook", "awx")).toEqual({ wait_for_result: true })
})

test("a kind that can't wait turns it off", () => {
  expect(waitFor("awx", "script")).toEqual({ wait_for_result: false })
})

test("the same kind, or no target, keeps what was chosen", () => {
  expect(waitFor("awx", "awx")).toEqual({})
  expect(waitFor("webhook", undefined)).toEqual({})
})
