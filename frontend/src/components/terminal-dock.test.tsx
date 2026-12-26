// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeEach, expect, test, vi } from "vitest"

import { TerminalClient } from "@/lib/terminal-client"
import { closeAllTerminals, showTerminal } from "@/lib/terminal-sessions"
import { TerminalDock } from "@/components/terminal-dock"
import { TerminalsButton } from "@/components/terminal-sessions"
import { TooltipProvider } from "@/components/ui/tooltip"

vi.mock("@/components/host-terminal-dialog", () => ({
  HostTerminalDialog: ({ host }: { host: { name: string } }) => (
    <p>choose a login for {host.name}</p>
  ),
}))
const { me } = vi.hoisted(() => ({
  me: { id: 7, ssh_terminal_enabled: true },
}))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me }) }))
vi.mock("@/lib/datetime", () => ({
  useDateFormat: () => ({ formatTime: () => "14:05" }),
}))

let ws: FakeSocket
class FakeSocket {
  static OPEN = 1
  readyState = 1
  sent: string[] = []
  onmessage: ((ev: { data: string }) => void) | null = null
  constructor() {
    ws = this // eslint-disable-line @typescript-eslint/no-this-alias
  }
  send(d: string) {
    this.sent.push(d)
  }
  close() {}
  hears(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) })
  }
}

async function open(id: string, name: string) {
  const host = { kind: "device" as const, id, name, address: "" }
  const started = new TerminalClient().start(host, { query: {} }, "", 7)
  const socket = ws
  await act(async () => {
    socket.hears({
      t: "ready",
      id,
      token: "x",
      keep: 120,
      started: 1,
      login: "Ops",
      username: "root",
      tenant: { id: "t", name: "Acme" },
      site: "Aarhus",
    })
    await started
  })
  return socket
}

beforeEach(() => {
  vi.stubGlobal("WebSocket", FakeSocket)
  window.matchMedia ??= (() => ({
    matches: false,
    addListener() {},
    removeListener() {},
    addEventListener() {},
    removeEventListener() {},
  })) as unknown as typeof window.matchMedia
})
afterEach(() => {
  act(() => closeAllTerminals())
  cleanup()
  sessionStorage.clear()
  vi.unstubAllGlobals()
})

test("the top bar has none once the terminal is off", async () => {
  me.ssh_terminal_enabled = false
  try {
    app()
    const socket = await open("s1", "sw1")
    fireEvent.click(screen.getByRole("button", { name: "Minimise" }))
    expect(screen.getByRole("button", { name: "1 open terminal" })).toBeTruthy()
    act(() => socket.hears({ t: "end", m: "Off", code: "off" }))
    expect(screen.queryByRole("button", { name: /open terminal/ })).toBeNull()
  } finally {
    me.ssh_terminal_enabled = true
  }
})

const app = () =>
  render(
    <TooltipProvider>
      <TerminalsButton />
      <TerminalDock person={7} />
    </TooltipProvider>
  )

test("the terminal is drawn, and again when it is brought back", async () => {
  app()
  await open("s1", "sw1")
  await waitFor(() => expect(document.querySelector(".xterm")).toBeTruthy())
  fireEvent.click(screen.getByRole("button", { name: "Minimise" }))
  expect(document.querySelector(".xterm")).toBeNull()
  fireEvent.click(screen.getByRole("button", { name: "1 open terminal" }))
  fireEvent.click(screen.getByRole("button", { name: /sw1.*Ops/ }))
  await waitFor(() => expect(document.querySelector(".xterm")).toBeTruthy())
})

test("Escape belongs to the program; the way out is named", async () => {
  app()
  const socket = await open("s1", "sw1")
  fireEvent.keyDown(document.activeElement ?? document.body, {
    key: "Escape",
  })
  expect(screen.getByRole("button", { name: "End session" })).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: "End session" }))
  expect(socket.sent.some((m) => m.includes('"end"'))).toBe(true)
  expect(screen.queryByRole("button", { name: /open terminal/ })).toBeNull()
})

test("the list says where each belongs and what happened to it", async () => {
  app()
  const one = await open("s1", "sw1")
  const two = await open("s2", "fw2")
  act(() => {
    showTerminal(null)
    one.hears({ t: "o", d: "news" })
    two.hears({ t: "end", m: "You were signed out." })
  })
  fireEvent.click(
    screen.getByRole("button", { name: "1 open terminal, new output" })
  )
  expect(screen.getAllByText("Acme · Aarhus · since 14:05")).toHaveLength(2)
  expect(screen.getByText("New output")).toBeTruthy()
  expect(screen.getByText("Ended")).toBeTruthy()
  // The ended one still shows why, and the way to a new one.
  fireEvent.click(screen.getByRole("button", { name: /fw2.*Ops/ }))
  expect(screen.getByText("You were signed out.")).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: "Reconnect" }))
  expect(screen.getByText("choose a login for fw2")).toBeTruthy()
})

test("End all asks once and ends all", async () => {
  app()
  const both = [await open("s1", "sw1"), await open("s2", "fw2")]
  act(() => showTerminal(null))
  fireEvent.click(screen.getByRole("button", { name: "2 open terminals" }))
  fireEvent.click(screen.getByRole("button", { name: "End all" }))
  expect(screen.getByText("End 2 sessions?")).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: "End all" }))
  for (const s of both)
    expect(s.sent.some((m) => m.includes('"end"'))).toBe(true)
})

test("a warning can be answered", async () => {
  app()
  const socket = await open("s1", "sw1")
  act(() => socket.hears({ t: "warn", why: "idle", left: 50 }))
  expect(screen.getByText(/^Ends in \d+ seconds$/)).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: "Stay connected" }))
  expect(socket.sent).toContain('{"t":"keep"}')
})
