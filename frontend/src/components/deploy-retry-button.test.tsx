// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, expect, test } from "vitest"

import type { DeployRun } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import { DeployRetryButton } from "./deploy-retry-button"

afterEach(cleanup)

const show = (can_retry: boolean) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <DeployRetryButton run={{ id: "1", can_retry } as DeployRun} />
      </TooltipProvider>
    </QueryClientProvider>
  )
const disabled = () => screen.getByRole<HTMLButtonElement>("button").disabled

test("a run that can't go again has a grey button that says so", () => {
  show(false)
  expect(disabled()).toBe(true)
  expect(screen.getByLabelText("Retry not possible")).toBeTruthy()
})

test("a run that can go again has a plain button", () => {
  show(true)
  expect(disabled()).toBe(false)
})
