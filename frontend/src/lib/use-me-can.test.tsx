// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { renderHook } from "@testing-library/react"
import type { ReactNode } from "react"
import { expect, it } from "vitest"

import { useMe } from "./use-me"

const withMe = (me: object) => {
  const qc = new QueryClient({
    defaultOptions: { queries: { staleTime: Infinity, retry: false } },
  })
  qc.setQueryData(["me"], { perms: [], permissions: {}, ...me })
  return renderHook(() => useMe(), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    ),
  }).result.current
}

// SNMP and the monitoring settings are menu entries for administrators. One
// who has that by a permission on users holds no `users.manage` slug.
it("shows an administrator by permission the entries for administrators", () => {
  expect(withMe({ can_manage_users: true }).can("users.manage")).toBe(true)
  expect(withMe({ can_manage_users: true }).can("jobs.manage")).toBe(false)
  expect(withMe({ can_manage_users: false }).can("users.manage")).toBe(false)
})
