// @vitest-environment jsdom
import type { ReactNode } from "react"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { Device, VirtualMachine } from "@/lib/api"
import { deviceConnectHost, vmConnectHost } from "@/lib/connect-host"
import { setProofAsker } from "@/lib/prove"
import type { ProofQuestion } from "@/lib/prove"
import type { HostAddress } from "@/lib/host-addresses"
import { keptFor, readKept, writeKept } from "@/lib/kept-here"
import { HostConnectMenu } from "./host-connect-menu"
import { HostTerminalDialog } from "./host-terminal-dialog"

// One Connect menu for devices and VMs: the same protocols and terminal
// entry, filled from the host, gated on that host type's `connect` verb.

const { meState, apiAllMock, offer, reach } = vi.hoisted(() => {
  const grants: Record<string, string[]> = {}
  const logins: Record<string, unknown>[] = []
  const addresses: HostAddress[] = []
  return {
    reach: { addresses, nat_rules: [] },
    meState: { grants, terminal: true },
    apiAllMock: vi.fn(),
    offer: { logins, best: "", may_save: true, keys_only: false },
  }
})

vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { username: "alice", ssh_terminal_enabled: meState.terminal },
    canDo: (type: string, action: string) =>
      (meState.grants[type] ?? []).includes(action),
  }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (url: string) =>
    url.endsWith("/addresses/")
      ? Promise.resolve(reach)
      : new Promise(() => {}),
}))
vi.mock("@/lib/api-all", () => ({ apiAll: apiAllMock }))
vi.mock("@/lib/logins", async (orig) => ({
  ...(await orig<object>()),
  useLoginChoices: () => ({ data: offer, isLoading: false, isError: false }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({
    children,
    to,
    params,
    search,
    ...rest
  }: {
    children?: ReactNode
    to: string
    params?: { id: string }
    search?: Record<string, string>
  }) => (
    <a
      href={`${to.replace("$id", params?.id ?? "")}?${new URLSearchParams(search).toString()}`}
      {...rest}
    >
      {children}
    </a>
  ),
}))
// xterm needs a real canvas; the terminal surface itself is not under test.
vi.mock("@xterm/xterm", () => ({
  Terminal: class {
    cols = 80
    rows = 24
    loadAddon() {}
    open() {}
    write() {}
    focus() {}
    dispose() {}
    onData() {}
    onResize() {}
  },
}))
vi.mock("@xterm/addon-fit", () => ({
  FitAddon: class {
    fit() {}
  },
}))
vi.mock("@xterm/xterm/css/xterm.css", () => ({}))

// Radix measures its checkbox; jsdom has nothing to measure with.
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)

const RealSocket = globalThis.WebSocket

const VM = {
  id: "vm1",
  name: "web1",
  primary_ip: { id: "ip1", ip_address: "10.8.8.8/24", dns_name: "" },
} as unknown as VirtualMachine

const DEVICE = {
  id: "dev1",
  name: "sw1",
  primary_ip: null,
  oob_ip: { id: "ip2", ip_address: "10.0.0.9", dns_name: "" },
} as unknown as Device

const PRIMARY: HostAddress = {
  kind: "primary",
  id: "ip1",
  address: "10.8.8.8",
  public: false,
  rule_id: null,
}
const PUBLIC: HostAddress = {
  kind: "nat",
  id: "ip9",
  address: "203.0.113.10",
  public: true,
  rule_id: "r1",
}

class FakeSocket {
  static OPEN = 1
  static all: FakeSocket[] = []
  readyState = 1
  url: string
  onmessage: ((ev: { data: string }) => void) | null = null
  onclose: (() => void) | null = null
  constructor(url: string) {
    this.url = url
    FakeSocket.all.push(this)
  }
  send() {}
  close() {}
  says(frame: Record<string, unknown>) {
    this.onmessage?.({ data: JSON.stringify(frame) })
  }
}

const PROTOCOLS = [
  {
    id: "p1",
    name: "SSH",
    url_template: "ssh://{username}@{host}:{port}",
    default_port: 22,
    icon: "",
    enabled: true,
  },
]

function results(url: string) {
  if (url.startsWith("/api/monitoring/connect-protocols/"))
    return { results: PROTOCOLS }
  if (url.startsWith("/api/monitoring/device-credentials/"))
    return {
      results: url.includes("virtual_machine=vm1")
        ? [{ id: "c1", name: "admin", username: "vmadmin", kind: "ssh_key" }]
        : [],
    }
  return { results: [] }
}

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
}

function openMenu() {
  const trigger = screen.getByRole("button", { name: /connect/i })
  fireEvent.keyDown(trigger, { key: "Enter" })
}

beforeEach(() => {
  meState.grants = { virtualmachine: ["view", "connect"] }
  meState.terminal = true
  offer.logins = []
  offer.best = ""
  reach.addresses = []
  apiAllMock.mockReset()
  apiAllMock.mockImplementation(async (url: string) => results(url))
  try {
    localStorage.clear()
  } catch {
    // storage unavailable
  }
})
afterEach(() => cleanup())

describe("HostConnectMenu on a VM", () => {
  it("queries the VM's protocols and credentials and offers the terminal", async () => {
    wrap(<HostConnectMenu host={vmConnectHost(VM)} />)
    openMenu()
    expect(await screen.findByText("vmadmin")).toBeTruthy()
    expect(screen.getByText("Open web terminal")).toBeTruthy()
    await screen.findByText("SSH")
    const urls = apiAllMock.mock.calls.map((c) => c[0] as string)
    expect(urls).toContain(
      "/api/monitoring/connect-protocols/?enabled=1&virtual_machine=vm1"
    )
    expect(urls).toContain(
      "/api/monitoring/device-credentials/?virtual_machine=vm1"
    )
  })

  it("fills {host} from the primary IP and {username} from the credential", async () => {
    keptFor(1, "t")
    writeKept("danbyte.connect.username.vm1", "vmadmin")
    wrap(<HostConnectMenu host={vmConnectHost(VM)} />)
    openMenu()
    const sub = await screen.findByText("SSH")
    fireEvent.keyDown(sub, { key: "ArrowRight" })
    expect(await screen.findByText("ssh://vmadmin@10.8.8.8:22")).toBeTruthy()
  })

  it("renders nothing without the VM connect verb", () => {
    meState.grants = {
      virtualmachine: ["view", "change"],
      device: ["view", "connect"],
    }
    const { container } = wrap(<HostConnectMenu host={vmConnectHost(VM)} />)
    expect(container.innerHTML).toBe("")
  })

  it("connects with one press when there is an obvious login", async () => {
    offer.logins = [{ choice: "device:c1", name: "ops", problem: "" }]
    offer.best = "device:c1"
    wrap(<HostConnectMenu host={vmConnectHost(VM)} />)
    openMenu()
    expect(await screen.findByText("Terminal as ops")).toBeTruthy()
    expect(screen.getByText("Pick another login")).toBeTruthy()
  })

  it("hides the terminal entry while the setting is off", async () => {
    meState.terminal = false
    wrap(<HostConnectMenu host={vmConnectHost(VM)} />)
    openMenu()
    await screen.findByText("SSH")
    expect(screen.queryByText("Open web terminal")).toBeNull()
  })
})

describe("HostConnectMenu on a device", () => {
  it("still filters on ?device= and uses the OOB IP when there is no primary", async () => {
    meState.grants = { device: ["view", "connect"] }
    writeKept("danbyte.connect.username.dev1", "")
    wrap(<HostConnectMenu host={deviceConnectHost(DEVICE)} />)
    openMenu()
    const sub = await screen.findByText("SSH")
    const urls = apiAllMock.mock.calls.map((c) => c[0] as string)
    expect(urls).toContain(
      "/api/monitoring/connect-protocols/?enabled=1&device=dev1"
    )
    fireEvent.keyDown(sub, { key: "ArrowRight" })
    expect(await screen.findByText("ssh://10.0.0.9:22")).toBeTruthy()
  })
})

describe("HostTerminalDialog on a VM", () => {
  const open = (as?: string) =>
    wrap(
      <HostTerminalDialog
        host={vmConnectHost(VM)}
        open
        onOpenChange={() => {}}
        as={as}
      />
    )

  it("asks for a typed login when none is kept", async () => {
    reach.addresses = [PRIMARY]
    open()
    expect(screen.getByText("Terminal - web1")).toBeTruthy()
    expect(
      (
        await screen.findByRole<HTMLInputElement>("textbox", {
          name: "Username",
        })
      ).value
    ).toBe("alice")
    // One address: nothing to choose.
    expect(screen.queryByText("Address")).toBeNull()
    // Not a password field: the browser would fill in the Danbyte password.
    expect(screen.getByLabelText<HTMLInputElement>("Password").type).toBe(
      "text"
    )
    expect(
      screen.getByRole("button", { name: "Save as a personal login" })
    ).toBeTruthy()
  })

  it("shows the host key before it trusts a machine, and sends what was agreed", async () => {
    FakeSocket.all = []
    const sockets = FakeSocket.all
    offer.logins = [
      {
        choice: "personal:p1",
        source: "personal",
        name: "AD admin",
        username: "adm-alice",
        kind: "ssh_password",
        port: 22,
        problem: "",
      },
    ]
    offer.best = "personal:p1"
    vi.stubGlobal("WebSocket", FakeSocket)
    try {
      // One press in the menu: no second one here.
      open("personal:p1")
      await waitFor(() => expect(sockets).toHaveLength(1))
      expect(sockets[0].url).toContain("/ws/ssh/vm/vm1/?")
      expect(sockets[0].url).toContain("login=personal%3Ap1")
      expect(sockets[0].url).not.toContain("accept")
      sockets[0].onmessage?.({
        data: JSON.stringify({
          t: "error",
          m: "Send your login to this virtual machine?",
          code: "hostkey_confirm",
          fingerprint: "SHA256:a+b/c",
          key_type: "ssh-ed25519",
          address: "10.8.8.8",
          seen: false,
          accepted: false,
          changed: "",
          whole: false,
        }),
      })
      expect(
        await screen.findByText("AD admin was never used on web1 before.")
      ).toBeTruthy()
      expect(screen.getByText("SHA256:a+b/c")).toBeTruthy()
      fireEvent.click(
        screen.getByRole("button", { name: "Accept and connect" })
      )
      await waitFor(() => expect(sockets).toHaveLength(2))
      expect(sockets[1].url).toContain("accept=SHA256%3Aa%2Bb%2Fc")

      // It asks who is there once, then goes on with the same answer.
      const refuse = (n: number) =>
        sockets[n].onmessage?.({
          data: JSON.stringify({
            t: "error",
            m: "Prove it's you to use this login.",
            code: "proof_required",
          }),
        })
      const asked: ProofQuestion[] = []
      setProofAsker((q) => asked.push(q))
      refuse(1)
      await waitFor(() => expect(asked).toHaveLength(1))
      expect(asked[0].hint).toBe("You can type a login instead.")
      asked[0].done()
      await waitFor(() => expect(sockets).toHaveLength(3))
      expect(sockets[2].url).toBe(sockets[1].url)
      refuse(2)
      expect(
        await screen.findByText("Prove it's you to use this login.")
      ).toBeTruthy()
      expect(asked).toHaveLength(1)
    } finally {
      setProofAsker(null)
      vi.stubGlobal("WebSocket", RealSocket)
    }
  })

  it("offers to use a login of your own here from now on", async () => {
    const mine = {
      choice: "personal:p1",
      source: "personal",
      name: "AD admin",
      username: "adm",
      problem: "",
      rule: "site",
    }
    offer.logins = [mine]
    offer.best = "personal:p1"
    open()
    const box = await screen.findByLabelText("Use this login here from now on")
    expect(box.getAttribute("aria-checked")).toBe("false")
    cleanup()
    // Not when it is that one already, nor for somebody else's.
    for (const over of [{ rule: "picked" }, { source: "shared", rule: "" }]) {
      offer.logins = [{ ...mine, ...over }]
      open()
      expect(await screen.findByText("Connect as")).toBeTruthy()
      expect(
        screen.queryByLabelText("Use this login here from now on")
      ).toBeNull()
      cleanup()
    }
  })
})

describe("choosing the address", () => {
  const MINE = {
    choice: "personal:p1",
    source: "personal",
    name: "AD admin",
    username: "adm",
    problem: "",
  }
  beforeEach(() => {
    keptFor(1, "t")
    FakeSocket.all = []
    vi.stubGlobal("WebSocket", FakeSocket)
    offer.logins = [MINE]
    offer.best = MINE.choice
    reach.addresses = [PRIMARY, PUBLIC]
  })
  afterEach(() => vi.stubGlobal("WebSocket", RealSocket))

  const open = () =>
    wrap(
      <HostTerminalDialog
        host={vmConnectHost(VM)}
        open
        onOpenChange={() => {}}
        as={MINE.choice}
      />
    )
  const socket = async (n: number) => {
    await waitFor(() => expect(FakeSocket.all).toHaveLength(n + 1))
    return FakeSocket.all[n]
  }

  it("goes to the primary address and names none, until one is chosen", async () => {
    open()
    expect((await socket(0)).url).not.toContain("address=")
  })

  it("uses the last choice for links and the terminal alike", async () => {
    wrap(<HostConnectMenu host={vmConnectHost(VM)} />)
    openMenu()
    expect(await screen.findByText("Public IP")).toBeTruthy()
    expect(screen.getByText("Primary IP")).toBeTruthy()
    fireEvent.click(screen.getByText("203.0.113.10"))
    expect(readKept("danbyte.connect.address.vm1")).toBe("ip9")
    fireEvent.keyDown(screen.getByText("SSH"), { key: "ArrowRight" })
    expect(await screen.findByText(/^ssh:.*203\.0\.113\.10:22$/)).toBeTruthy()
    cleanup()
    open()
    expect((await socket(0)).url).toContain("address=ip9")
  })

  it("forgets a choice that is no address of the host any more", async () => {
    writeKept("danbyte.connect.address.vm1", "gone")
    open()
    expect((await socket(0)).url).not.toContain("address=")
  })

  it("says yes to a key only for the address that showed it", async () => {
    writeKept("danbyte.connect.address.vm1", "ip9")
    open()
    ;(await socket(0)).says({
      t: "error",
      m: "Send your login to this virtual machine?",
      code: "hostkey_confirm",
      fingerprint: "SHA256:x",
      key_type: "ssh-ed25519",
      address: "203.0.113.10",
      seen: true,
      accepted: false,
      changed: "address",
      whole: false,
    })
    expect(
      await screen.findByText(
        "AD admin was never used at this address of web1."
      )
    ).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Accept and connect" }))
    const next = await socket(1)
    expect(next.url).toContain("address=ip9")
    expect(next.url).toContain("accept=SHA256%3Ax")
  })

  it("shows the choice after nothing answered", async () => {
    open()
    ;(await socket(0)).says({
      t: "error",
      m: "The virtual machine didn't answer at 10.8.8.8 in time. You can choose another address.",
      code: "no_answer",
    })
    expect(await screen.findByText(/You can choose another/)).toBeTruthy()
    expect(screen.getByText("Address")).toBeTruthy()
  })
})
