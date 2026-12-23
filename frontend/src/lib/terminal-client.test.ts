// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from "vitest"

import type { ConnectHost } from "@/lib/connect-host"
import {
  TerminalClient,
  restoreTerminals,
  terminalClient,
} from "@/lib/terminal-client"
import {
  closeAllTerminals,
  closeTerminal,
  reloadsWithTerminals,
  savedTerminals,
  showTerminal,
  terminals,
  terminalsAreOf,
} from "@/lib/terminal-sessions"

const HOST: ConnectHost = { kind: "device", id: "d1", name: "sw1", address: "" }
const READY = {
  t: "ready",
  id: "s1",
  token: "secret",
  boot: "b1",
  started: 1000,
  keep: 120,
  login: "ops",
  username: "root",
  tenant: { id: "t1", name: "Acme" },
  site: "Aarhus",
}

let sockets: FakeSocket[] = []
class FakeSocket {
  static OPEN = 1
  readyState = 1
  sent: Record<string, unknown>[] = []
  onopen: (() => void) | null = null
  onmessage: ((ev: { data: string }) => void) | null = null
  onclose: (() => void) | null = null
  constructor(public url: string) {
    sockets.push(this)
  }
  send(d: string) {
    this.sent.push(JSON.parse(d) as Record<string, unknown>)
  }
  close() {
    this.readyState = 3
  }
  hears(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) })
  }
  drops() {
    this.readyState = 3
    this.onclose?.()
  }
  of(t: string) {
    return this.sent.filter((m) => m.t === t)
  }
}
const last = () => sockets[sockets.length - 1]
const session = () => terminals().sessions[0]
const drawn = (c: TerminalClient) =>
  new Promise<void>((r) => c.term.write("", r))

async function opened(ready = READY) {
  const client = new TerminalClient()
  const started = client.start(HOST, { query: { credential: "c1" } }, false, 7)
  last().hears(ready)
  await started
  return { client, ws: last() }
}

beforeEach(() => {
  sockets = []
  vi.stubGlobal("WebSocket", FakeSocket)
})
afterEach(() => {
  closeAllTerminals()
  sessionStorage.clear()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

test("a typed login goes over the socket, never into the address", async () => {
  const client = new TerminalClient()
  const started = client.start(
    HOST,
    {
      query: { mode: "interactive" },
      typed: { username: "ann", password: "pw" },
    },
    false,
    7
  )
  last().hears({ t: "need_auth" })
  expect(last().url).not.toContain("pw")
  expect(last().sent).toEqual([{ t: "auth", username: "ann", password: "pw" }])
  last().hears(READY)
  expect(await started).toEqual({ ok: true, id: "s1" })
  // Nor is it kept for later.
  expect(JSON.stringify(sessionStorage)).not.toContain("pw")
})

test("a refusal goes back whole, and nothing is listed", async () => {
  const client = new TerminalClient()
  const started = client.start(HOST, { query: {} }, false, 7)
  const error = { t: "error", m: "No.", code: "hostkey_confirm", changed: true }
  last().hears(error)
  expect(await started).toEqual({
    ok: false,
    message: "No.",
    code: "hostkey_confirm",
    frame: error,
  })
  expect(terminals().sessions).toEqual([])
})

test("it says what it belongs to, and that output came while away", async () => {
  const { ws } = await opened()
  expect(session()).toMatchObject({
    phase: "open",
    login: "ops",
    username: "root",
    site: "Aarhus",
    started: 1_000_000,
    unread: false,
  })
  expect(terminals().shown).toBe("s1")
  ws.hears({ t: "o", d: "a" })
  expect(session().unread).toBe(false)
  showTerminal(null)
  ws.hears({ t: "o", d: "b" })
  expect(session().unread).toBe(true)
  showTerminal("s1")
  expect(session().unread).toBe(false)
})

test("a stamp is returned once its output is drawn", async () => {
  const { client, ws } = await opened()
  ws.hears({ t: "o", d: "x", k: "stamp" })
  await drawn(client)
  expect(ws.of("k")).toEqual([{ t: "k", k: "stamp" }])
})

test("what is shown again answers no question of the program", async () => {
  const { client, ws } = await opened()
  // Live, a terminal answers "what are you".
  ws.hears({ t: "o", d: "\x1b[c" })
  await drawn(client)
  expect(ws.of("i")).toHaveLength(1)
  ws.hears({ t: "replay", d: "\x1b[c\x1b[6nold output" })
  await drawn(client)
  expect(ws.of("i")).toHaveLength(1)
  // And typing works again after it.
  ws.hears({ t: "o", d: "\x1b[c" })
  await drawn(client)
  expect(ws.of("i")).toHaveLength(2)
})

test("a lost connection picks the same session up", async () => {
  const { client, ws } = await opened()
  ws.drops()
  expect(session().phase).toBe("lost")
  const again = last()
  expect(again).not.toBe(ws)
  expect(again.url).toMatch(/\/ws\/ssh\/resume\/$/)
  again.onopen?.()
  expect(again.sent).toEqual([{ t: "resume", id: "s1", token: "secret" }])
  again.hears({ ...READY, token: undefined, again: true })
  await vi.waitFor(() => expect(session().phase).toBe("open"))
  expect(terminalClient("s1")).toBe(client)
})

test("a restart of Danbyte is said, not frozen", async () => {
  const { ws } = await opened()
  ws.drops()
  last().hears({ t: "gone", m: "Not there.", boot: "b2" })
  await vi.waitFor(() => expect(session().phase).toBe("ended"))
  expect(session().message).toMatch(/restarted/)
  expect(savedTerminals()).toEqual([])
})

test("no answer to a ping is a lost connection", async () => {
  vi.useFakeTimers()
  const { ws } = await opened()
  vi.advanceTimersByTime(15_000)
  expect(ws.of("p")).toHaveLength(1)
  ws.hears({ t: "p" })
  vi.advanceTimersByTime(15_000)
  expect(session().phase).toBe("open")
  vi.advanceTimersByTime(15_000)
  expect(session().phase).toBe("lost")
})

test("the server's end is shown with its reason, and stays listed", async () => {
  const { ws } = await opened()
  ws.hears({ t: "warn", why: "idle", left: 50 })
  expect(session().warning?.why).toBe("idle")
  ws.hears({ t: "end", m: "You were signed out.", code: "signed_out" })
  expect(session()).toMatchObject({
    phase: "ended",
    message: "You were signed out.",
    warning: null,
  })
})

test("a reloaded page finds its own sessions, and nobody else's", async () => {
  await opened()
  const [saved] = savedTerminals()
  closeAllTerminals()
  sockets = []
  sessionStorage.setItem(
    "danbyte-terminals",
    JSON.stringify([saved, { ...saved, id: "s2", person: 8 }])
  )
  restoreTerminals(7)
  expect(terminals().sessions.map((s) => [s.id, s.phase])).toEqual([
    ["s1", "lost"],
  ])
  expect(sockets).toHaveLength(1)
  expect(savedTerminals().map((s) => s.id)).toEqual(["s1"])
})

test("a copy of the tab lets go of what the first one has", async () => {
  vi.useFakeTimers()
  await opened()
  const saved = savedTerminals()
  closeAllTerminals()
  sessionStorage.setItem("danbyte-terminals", JSON.stringify(saved))
  restoreTerminals(7)
  for (let n = 0; n < 12 && terminals().sessions.length; n++) {
    last().hears({ t: "busy" })
    await vi.advanceTimersByTimeAsync(4000)
  }
  expect(terminals().sessions).toEqual([])
})

test("ending one ends it on the machine; so does somebody else signing in", async () => {
  const { ws } = await opened()
  closeTerminal("s1")
  expect(ws.of("end")).toHaveLength(1)
  expect(savedTerminals()).toEqual([])
  terminalsAreOf(7)
  const { ws: next } = await opened()
  terminalsAreOf(7)
  expect(terminals().sessions).toHaveLength(1)
  terminalsAreOf(8)
  expect(next.of("end")).toHaveLength(1)
  expect(terminals().sessions).toEqual([])
})

test("the browser asks before it closes a tab with open sessions", async () => {
  const leaving = () => {
    const e = new Event("beforeunload", { cancelable: true })
    window.dispatchEvent(e)
    return e.defaultPrevented
  }
  expect(leaving()).toBe(false)
  const { ws } = await opened()
  expect(leaving()).toBe(true)
  // Danbyte's own reload loses nothing: the session waits on the server.
  reloadsWithTerminals()
  expect(leaving()).toBe(false)
  ws.hears({ t: "end", m: "Bye." })
  expect(leaving()).toBe(false)
})

test("a reload that would lose a session still asks", async () => {
  await opened({ ...READY, keep: 0 })
  reloadsWithTerminals()
  const e = new Event("beforeunload", { cancelable: true })
  window.dispatchEvent(e)
  expect(e.defaultPrevented).toBe(true)
})

test("with nothing kept on the server, nothing is kept here", async () => {
  const { ws } = await opened({ ...READY, keep: 0 })
  expect(savedTerminals()).toEqual([])
  ws.drops()
  expect(session().phase).toBe("ended")
})
