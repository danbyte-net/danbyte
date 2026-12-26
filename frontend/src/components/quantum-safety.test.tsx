// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import type {
  IPSecProfile,
  IPSecProfileWritePayload,
  KeyExchangeMethod,
  QuantumSafety,
  QuantumSafetyValue,
} from "@/lib/api"
import { quantumSafetyColumn } from "@/components/cells/quantum-safety-cell"
import { useTableFilters } from "@/components/table-filters"
import { groupOptions } from "@/lib/key-exchange"
import { IPSecProfileForm } from "./ipsec-profile-form"

// The post-quantum part of an IPsec profile and the key exchange label (#583).

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canDo: () => true }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => () => {},
  useRouterState: (opts: {
    select: (s: { location: { search: object } }) => unknown
  }) => opts.select({ location: { search: {} } }),
}))

const method = (
  number: number,
  name: string,
  judgement: KeyExchangeMethod["judgement"],
  additional = ""
): KeyExchangeMethod => ({
  number,
  name,
  label: `${number} - ${name}`,
  judgement,
  additional,
})
const METHODS = [
  method(2, "MODP 1024", "weak"),
  method(14, "MODP 2048", "fine"),
  method(36, "ML-KEM-768", "quantum_safe", "ml-kem-768"),
]

afterEach(cleanup)

describe("the group options", () => {
  it("puts post-quantum and weak groups under their own heading", () => {
    const { options, groups } = groupOptions(METHODS, "14", 2)
    expect(options.map((o) => o.value)).toEqual(["14"])
    expect(groups.map((g) => g.label)).toEqual(["Post-quantum", "Weak"])
  })
  it("offers no post-quantum group on IKEv1", () => {
    expect(groupOptions(METHODS, "14", 1).groups.map((g) => g.label)).toEqual([
      "Weak",
    ])
  })
  it("keeps a number that isn't on the list", () => {
    expect(groupOptions(METHODS, "999", 2).options[0]).toEqual({
      value: "999",
      label: "999 - not a known group",
    })
  })
})

describe("the key exchange filter", () => {
  interface Row {
    id: string
    quantum_safety: QuantumSafety
  }
  const row = (value: QuantumSafetyValue): Row => ({
    id: value,
    quantum_safety: { value, label: value, reason: "" },
  })
  const rows = [
    row("quantum_safe"),
    row("may_fall_back"),
    row("classical"),
    row("unknown"),
  ]
  const columns = [quantumSafetyColumn<Row>()]

  it("shows everything that isn't quantum-safe with one tick", () => {
    const seed = { quantum_safety: ["not_quantum_safe"] }
    const { result } = renderHook(() => useTableFilters(columns, rows, seed))
    expect(result.current.filteredRows.map((r) => r.id)).toEqual([
      "may_fall_back",
      "classical",
      "unknown",
    ])
  })
  it("still filters one label", () => {
    const seed = { quantum_safety: ["quantum_safe"] }
    const { result } = renderHook(() => useTableFilters(columns, rows, seed))
    expect(result.current.filteredRows.map((r) => r.id)).toEqual([
      "quantum_safe",
    ])
  })
})

describe("the profile form", () => {
  const item = {
    id: "p1",
    name: "HQ",
    ike_version: 2,
    encryption: "aes-256-cbc",
    authentication: "hmac-sha256",
    dh_group: 14,
    pfs_group: null,
    sa_lifetime: null,
    psk_set: false,
    ipsec_encryption: "",
    ipsec_authentication: "",
    ipsec_lifetime: null,
    additional_key_exchanges: ["ml-kem-768"],
    kem_policy: "optional",
    ppk_policy: "",
    ppk_id: "",
    ppk_set: false,
    description: "",
  } as unknown as IPSecProfile

  beforeEach(() => {
    apiMock.mockReset()
    apiMock.mockImplementation((path) =>
      Promise.resolve(path.includes("key-exchanges") ? METHODS : item)
    )
  })

  const show = (profile?: IPSecProfile) =>
    render(
      <QueryClientProvider client={new QueryClient()}>
        <IPSecProfileForm
          item={profile}
          onSaved={() => {}}
          onCancel={() => {}}
        />
      </QueryClientProvider>
    )
  const save = async () => {
    fireEvent.submit(document.querySelector("form")!)
    let body: IPSecProfileWritePayload | undefined
    await waitFor(() => {
      const call = apiMock.mock.calls.find((c) => c[1]?.body)
      expect(call).toBeTruthy()
      body = JSON.parse(call![1]!.body as string) as IPSecProfileWritePayload
    })
    return body!
  }

  it("keeps the new sections closed on a plain profile", () => {
    show()
    expect(screen.getByText("Same as IKE")).toBeTruthy()
    expect(screen.getByText("Off", { selector: "button" })).toBeTruthy()
    expect(screen.queryByText("Additional key exchange")).toBeNull()
  })

  it("sends the policy with the exchanges", async () => {
    show(item)
    expect(screen.getByText("Additional key exchange")).toBeTruthy()
    const body = await save()
    expect(body.additional_key_exchanges).toEqual(["ml-kem-768"])
    expect(body.kem_policy).toBe("optional")
    expect(body.ipsec_encryption).toBe("")
  })

  it("drops them on IKEv1 and says so", async () => {
    show({ ...item, ike_version: 1 })
    expect(screen.getByText(/removed on save/)).toBeTruthy()
    const body = await save()
    expect(body.additional_key_exchanges).toEqual([])
    expect(body.kem_policy).toBe("")
  })
})
