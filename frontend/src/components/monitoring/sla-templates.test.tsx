// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { SlaAgreement } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import { SlaTemplateLine } from "./sla-templates"

const posted: string[] = []
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (url: string) => {
    posted.push(url)
    return Promise.resolve({ synced: true })
  },
}))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ canDo: () => true }) }))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
}))

afterEach(cleanup)

const agreement = {
  id: "a",
  name: "Acme",
  status: "active",
  template_detail: {
    id: "t",
    name: "Bronze",
    differs: ["target_pct"],
    changes: [{ field: "target_pct", here: "99.20%", template: "99.50%" }],
  },
} as unknown as SlaAgreement

describe("an agreement that differs from its template", () => {
  it("shows both values, and what a sync changes before it does it", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider delayDuration={0}>
          <SlaTemplateLine agreement={agreement} onSynced={vi.fn()} />
        </TooltipProvider>
      </QueryClientProvider>
    )
    fireEvent.focus(screen.getByText("Differs · 1"))
    expect(
      (await screen.findAllByText("Target: 99.20% here, 99.50% in Bronze"))
        .length
    ).toBeGreaterThan(0)

    fireEvent.click(screen.getByRole("button", { name: "Sync…" }))
    expect(screen.getByText("99.20%")).toBeTruthy()
    expect(screen.getByText("99.50%")).toBeTruthy()
    expect(posted).toEqual([])
    fireEvent.click(screen.getByRole("button", { name: "Sync" }))
    await vi.waitFor(() => expect(posted[0]).toContain("/a/sync-template/"))
  })
})
