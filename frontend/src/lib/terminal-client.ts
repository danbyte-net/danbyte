import { Terminal } from "@xterm/xterm"
import { FitAddon } from "@xterm/addon-fit"
import "@xterm/xterm/css/xterm.css"

import { terminalSocketPath } from "@/lib/connect-host"
import type { ConnectHost } from "@/lib/connect-host"
import {
  addTerminal,
  changeTerminal,
  forget,
  keepSaved,
  savedTerminals,
  terminals,
} from "@/lib/terminal-sessions"
import type { SavedTerminal, TerminalInfo } from "@/lib/terminal-sessions"

// One browser terminal: the screen (xterm) and its socket. The server keeps the
// SSH session (monitoring/ssh_sessions.py); this is a window on it, and finds
// it again when the connection breaks or the page is reloaded.

/** How the person signs in on the machine: a login the server has, by the
 * query that names it, or one typed for this session only. */
export interface TerminalLogin {
  query: Record<string, string>
  typed?: { username: string; password: string }
}

/** A host key the person has to agree to (monitoring/terminal_login.py). */
export interface HostKeyQuestion {
  address: string
  key_type: string
  fingerprint: string
  /** Seen on this machine before, or accepted for it by somebody. */
  seen: boolean
  accepted: boolean
  /** What is another one than last time, for this login. */
  changed: "" | "key" | "address"
  /** Agreeing accepts the key for everybody, not for this login alone. */
  whole: boolean
}

export type StartResult =
  | { ok: true; id: string }
  | {
      ok: false
      message: string
      code: string | null
      question?: HostKeyQuestion
    }

interface Frame extends Partial<HostKeyQuestion> {
  t?: string
  d?: string
  m?: string
  k?: string
  code?: string | null
  why?: "" | "idle" | "life"
  left?: number
  id?: string
  token?: string
  boot?: string
  started?: number
  keep?: number
  login?: string
  username?: string
  tenant?: { id: string; name: string }
  site?: string
}

/** Lines kept on screen to scroll back to. */
const SCROLLBACK = 5000
const PING_MS = 15_000
/** A copy of the tab, or a page that is still closing, has the session. */
const BUSY_MS = 10_000
const RETRY_MS = [200, 500, 1000, 2000, 4000]

const COLOURS = {
  background: "#09090b",
  foreground: "#e4e4e7",
  cursor: "#e4e4e7",
  selectionBackground: "#3f3f46",
  black: "#18181b",
  red: "#ef4444",
  green: "#22c55e",
  yellow: "#eab308",
  blue: "#3b82f6",
  magenta: "#a855f7",
  cyan: "#06b6d4",
  white: "#e4e4e7",
  brightBlack: "#52525b",
  brightRed: "#f87171",
  brightGreen: "#4ade80",
  brightYellow: "#facc15",
  brightBlue: "#60a5fa",
  brightMagenta: "#c084fc",
  brightCyan: "#22d3ee",
  brightWhite: "#fafafa",
}

const clients = new Map<string, TerminalClient>()

/** The screen of a session, for the dialog that shows it. */
export function terminalClient(id: string): TerminalClient | undefined {
  return clients.get(id)
}

function socket(path: string): WebSocket {
  const proto = window.location.protocol === "https:" ? "wss" : "ws"
  return new WebSocket(`${proto}://${window.location.host}${path}`)
}

function read(ev: MessageEvent): Frame {
  try {
    return JSON.parse(ev.data as string) as Frame
  } catch {
    return {}
  }
}

export class TerminalClient {
  readonly term: Terminal
  private fit = new FitAddon()
  /** Moved into the dialog that shows it, and out again. */
  private box = document.createElement("div")
  private ws: WebSocket | null = null
  private saved: SavedTerminal | null = null
  private replaying = false
  private over = false
  private ping: number | undefined
  private waiting = false

  constructor() {
    this.term = new Terminal({
      cursorBlink: true,
      fontSize: 13,
      scrollback: SCROLLBACK,
      fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
      theme: COLOURS,
    })
    this.term.loadAddon(this.fit)
    this.box.className = "h-full w-full"
    this.term.onData((d) => {
      // What is shown again after a reload may hold a program's question to the
      // terminal. It was answered then; answering now would type into the shell.
      if (!this.replaying) this.say({ t: "i", d })
    })
    this.term.onResize(({ cols, rows }) => this.say({ t: "r", cols, rows }))
  }

  private get id(): string {
    return this.saved?.id ?? ""
  }

  private say(msg: Record<string, unknown>): void {
    if (this.ws?.readyState === WebSocket.OPEN)
      this.ws.send(JSON.stringify(msg))
  }

  /** Any input keeps it open; this is the same without typing. */
  stay(): void {
    this.say({ t: "keep" })
  }

  // ── Opening ───────────────────────────────────────────────────────────────

  start(
    host: ConnectHost,
    login: TerminalLogin,
    /** The fingerprint the person agreed to. */
    accept: string,
    person: number
  ): Promise<StartResult> {
    const params = new URLSearchParams({
      cols: "80",
      rows: "24",
      ...login.query,
    })
    if (accept) params.set("accept", accept)
    const ws = socket(`${terminalSocketPath(host)}?${params}`)
    this.ws = ws
    return new Promise((resolve) => {
      let failed: Frame | null = null
      ws.onmessage = (ev) => {
        const msg = read(ev)
        if (msg.t === "need_auth" && login.typed)
          ws.send(JSON.stringify({ t: "auth", ...login.typed }))
        else if (msg.t === "error" || msg.t === "end") failed = msg
        else if (msg.t === "ready" && msg.id && msg.token) {
          const info: TerminalInfo = {
            host,
            login: msg.login ?? "",
            username: msg.username ?? "",
            tenant: msg.tenant ?? { id: "", name: "" },
            site: msg.site ?? "",
            started: (msg.started ?? Date.now() / 1000) * 1000,
          }
          this.saved = {
            ...info,
            id: msg.id,
            token: msg.token,
            person,
            keep: msg.keep ?? 0,
            boot: msg.boot ?? "",
          }
          this.list("open", true)
          this.listen(ws)
          this.tellSize()
          resolve({ ok: true, id: msg.id })
          return
        }
        if (failed) this.failed(resolve, failed)
      }
      ws.onclose = () => this.failed(resolve, failed)
    })
  }

  private failed(resolve: (r: StartResult) => void, why: Frame | null): void {
    if (this.over) return
    this.dispose()
    resolve({
      ok: false,
      message: why?.m || "Connection failed.",
      code: why?.code ?? null,
      ...(why?.code === "hostkey_confirm" && why.fingerprint
        ? { question: why as HostKeyQuestion }
        : {}),
    })
  }

  private list(phase: "open" | "lost", show: boolean): void {
    const { token, person, keep, boot, ...info } = this.saved!
    clients.set(info.id, this)
    if (keep)
      keepSaved((s) => [...s.filter((x) => x.id !== info.id), this.saved!])
    addTerminal(
      { ...info, phase, unread: false, message: "", warning: null },
      this,
      show
    )
  }

  // ── While it is open ──────────────────────────────────────────────────────

  private listen(ws: WebSocket): void {
    ws.onmessage = (ev) => this.hear(read(ev))
    ws.onclose = () => {
      if (this.ws === ws) void this.lost()
    }
    window.clearInterval(this.ping)
    this.waiting = false
    this.ping = window.setInterval(() => {
      // A dead network says nothing: no answer to the last one is the sign.
      if (this.waiting) {
        ws.onclose = ws.onmessage = null
        ws.close()
        void this.lost()
        return
      }
      this.waiting = true
      this.say({ t: "p" })
    }, PING_MS)
  }

  private hear(msg: Frame): void {
    this.waiting = false
    if (msg.t === "o" && msg.d != null) {
      // Told once it is drawn, so a host that floods waits for the screen.
      this.term.write(msg.d, () => {
        if (msg.k) this.say({ t: "k", k: msg.k })
      })
      if (terminals().shown !== this.id)
        changeTerminal(this.id, { unread: true })
    } else if (msg.t === "replay") {
      this.replaying = true
      this.term.reset()
      this.term.write(msg.d ?? "", () => {
        this.replaying = false
        this.tellSize()
      })
    } else if (msg.t === "warn") {
      changeTerminal(this.id, {
        warning: msg.why
          ? { why: msg.why, at: Date.now() + (msg.left ?? 0) * 1000 }
          : null,
      })
    } else if (msg.t === "end") this.ended(msg.m || "The session ended.")
  }

  private ended(message: string): void {
    this.hangUp()
    keepSaved((s) => s.filter((x) => x.id !== this.id))
    this.term.write(`\r\n\x1b[0;33m${message}\x1b[0m\r\n`)
    changeTerminal(this.id, { phase: "ended", message, warning: null })
  }

  /** Fresh, and one row off first: a full-screen program draws again only when
   * the size changes. */
  private tellSize(): void {
    const { cols, rows } = this.term
    this.say({ t: "r", cols, rows: Math.max(1, rows - 1) })
    this.say({ t: "r", cols, rows })
  }

  // ── Picking it up again ───────────────────────────────────────────────────

  /** A page that was reloaded. */
  async restore(saved: SavedTerminal): Promise<void> {
    this.saved = saved
    this.list("lost", false)
    await this.pickUp(true)
  }

  private async lost(): Promise<void> {
    if (this.over) return
    this.hangUp()
    if (!this.saved?.keep) {
      this.ended("The connection was lost, and the session ended with it.")
      return
    }
    changeTerminal(this.id, { phase: "lost", warning: null })
    await this.pickUp(false)
  }

  private async pickUp(reloaded: boolean): Promise<void> {
    const { id, keep, boot } = this.saved!
    const since = Date.now()
    for (let n = 0; !this.over; n++) {
      const got = await this.ask()
      if (this.over) return
      const passed = Date.now() - since
      if (got.t === "ready") {
        changeTerminal(id, { phase: "open" })
        return
      }
      if (got.t === "gone") {
        this.ended(
          got.boot && got.boot !== boot
            ? "Danbyte was restarted, and the session ended with it."
            : (got.m ?? "The session is no longer there.")
        )
        return
      }
      if (got.t === "busy" && reloaded && passed > BUSY_MS) {
        // This tab is a copy: the session is the other one's.
        forget(id)
        return
      }
      if (passed > keep * 1000 + BUSY_MS) {
        this.ended("The connection was lost for too long. The session ended.")
        return
      }
      await new Promise((r) =>
        setTimeout(r, RETRY_MS[Math.min(n, RETRY_MS.length - 1)])
      )
    }
  }

  /** One try: the first answer, or nothing when there is no connection. */
  private ask(): Promise<Frame> {
    return new Promise((resolve) => {
      const ws = socket("/ws/ssh/resume/")
      const { id, token } = this.saved!
      this.ws = ws
      const late = window.setTimeout(() => {
        ws.onclose = null
        ws.close()
        resolve({})
      }, PING_MS)
      const answer = (msg: Frame) => {
        window.clearTimeout(late)
        resolve(msg)
      }
      ws.onopen = () => ws.send(JSON.stringify({ t: "resume", id, token }))
      ws.onclose = () => answer({})
      ws.onmessage = (ev) => {
        const msg = read(ev)
        if (msg.t === "ready") this.listen(ws)
        answer(msg)
      }
    })
  }

  // ── On the screen ─────────────────────────────────────────────────────────

  mount(into: HTMLElement): () => void {
    into.appendChild(this.box)
    if (!this.term.element) this.term.open(this.box)
    this.resize()
    this.term.focus()
    const ro =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => this.resize())
    ro?.observe(into)
    return () => {
      ro?.disconnect()
      this.box.remove()
    }
  }

  private resize(): void {
    try {
      this.fit.fit()
    } catch {
      // The box has no size yet.
    }
  }

  // ── The end ───────────────────────────────────────────────────────────────

  end(): void {
    this.say({ t: "end" })
  }

  private hangUp(): void {
    window.clearInterval(this.ping)
    const ws = this.ws
    this.ws = null
    if (ws) {
      ws.onclose = ws.onmessage = null
      ws.close()
    }
  }

  dispose(): void {
    if (this.over) return
    this.over = true
    this.hangUp()
    if (this.saved) clients.delete(this.id)
    this.term.dispose()
    this.box.remove()
  }
}

/** The sessions this tab had before it was reloaded. Somebody else's, after
 * another sign-in in the same tab, are dropped. */
export function restoreTerminals(person: number): void {
  keepSaved((saved) => saved.filter((s) => s.person === person))
  for (const saved of savedTerminals())
    if (!clients.has(saved.id)) void new TerminalClient().restore(saved)
}
