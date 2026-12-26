import { useEffect, useRef, useState } from "react"

import { ApiError, api } from "@/lib/api"
import type { PresenceMode, PresencePayload } from "@/lib/api"

const HEARTBEAT_MS = 15_000
const WS_PING_MS = 20_000
const WS_RETRY_MS = 10_000
const SIGNED_OUT = 4401

export const NOBODY: PresencePayload = {
  present: [],
  others: { count: 0, editing: 0 },
  saved: null,
}

/** Tells this page apart from the same person's other tabs. Not
 *  `crypto.randomUUID`: an install on plain HTTP doesn't have it. */
function newClient(): string {
  return Math.random().toString(36).slice(2) + Date.now().toString(36)
}

/**
 * Announce that the current user is viewing/editing an object, and learn who
 * else is here - in real time.
 *
 * Transport is **WebSocket-first** (`/ws/presence/`): the server pushes the
 * present list the instant anyone joins, leaves, saves or starts editing. If
 * the WS can't be established (proxy not wired, network), it **falls back to
 * polling** the `/api/presence/heartbeat/` endpoint every 15s - so presence
 * still works, just less instantly. Both transports share one Redis store, so
 * WS and polling clients see each other.
 *
 * Best-effort throughout: any failure yields an empty list, never throws into
 * the page. Pass `objectId = undefined` to disable while the object loads.
 */
export function usePresence(
  objectType: string,
  objectId: string | undefined,
  mode: PresenceMode = "viewing"
): PresencePayload {
  const [here, setHere] = useState<PresencePayload>(NOBODY)
  // Latest mode in a ref so the polling path always sends the current mode
  // without re-creating the connection.
  const modeRef = useRef(mode)
  modeRef.current = mode
  const wsRef = useRef<WebSocket | null>(null)

  useEffect(() => {
    setHere(NOBODY)
    if (!objectId) return
    let stopped = false
    let polled = false
    let over = false
    let pollTimer: number | undefined
    let pingTimer: number | undefined
    let retryTimer: number | undefined
    const client = newClient()
    // A save from before this page asked is in what it loaded.
    let known: number | null | undefined
    const receive = (msg: PresencePayload) => {
      const at = msg.saved?.at ?? null
      if (known === undefined) known = at
      setHere(at === known ? { ...msg, saved: null } : msg)
    }

    // ─── polling fallback ────────────────────────────────────────────────
    /** Resolves to whether the server still lets this page know. */
    const beat = async (): Promise<boolean> => {
      polled = true
      try {
        const res = await api<PresencePayload>("/api/presence/heartbeat/", {
          method: "POST",
          body: JSON.stringify({
            object_type: objectType,
            object_id: objectId,
            mode: modeRef.current,
            client,
          }),
        })
        if (!stopped) receive(res)
        return true
      } catch (e) {
        // A no is final for this page; anything else may pass.
        if (e instanceof ApiError && [401, 403, 404].includes(e.status)) end()
        return false
      }
    }
    // Access is over: no names, and nothing that asks for them again.
    const end = () => {
      over = true
      polled = false
      window.clearInterval(pollTimer)
      window.clearTimeout(retryTimer)
      pollTimer = undefined
      if (!stopped) setHere(NOBODY)
    }
    const startPolling = () => {
      if (pollTimer || stopped || over) return
      beat()
      pollTimer = window.setInterval(beat, HEARTBEAT_MS)
    }

    // Closing a socket leaves by itself; a page that polled has to say so.
    // `keepalive` lets it finish even as the page unloads.
    const leave = () => {
      if (!polled) return
      polled = false
      api("/api/presence/leave/", {
        method: "POST",
        body: JSON.stringify({
          object_type: objectType,
          object_id: objectId,
          client,
        }),
        keepalive: true,
      }).catch(() => {})
    }
    const stopPolling = () => {
      window.clearInterval(pollTimer)
      pollTimer = undefined
      leave()
    }
    // A closed tab runs no cleanup.
    window.addEventListener("pagehide", leave)

    // ─── websocket (preferred) ───────────────────────────────────────────
    let ws: WebSocket | null = null
    let worked = false
    const connect = () => {
      if (stopped || over) return
      try {
        const proto = window.location.protocol === "https:" ? "wss" : "ws"
        const q = new URLSearchParams({
          object_type: objectType,
          object_id: objectId,
          mode: modeRef.current,
        })
        ws = new WebSocket(
          `${proto}://${window.location.host}/ws/presence/?${q.toString()}`
        )
      } catch {
        startPolling()
        return
      }
      wsRef.current = ws
      ws.onmessage = (e) => {
        if (stopped) return
        try {
          const msg = JSON.parse(e.data) as PresencePayload
          if (Array.isArray(msg.present)) receive(msg)
        } catch {
          /* ignore malformed frame */
        }
      }
      ws.onopen = () => {
        worked = true
        stopPolling()
        // Keep the server-side TTL warm.
        pingTimer = window.setInterval(() => {
          try {
            ws?.send(JSON.stringify({ type: "ping" }))
          } catch {
            /* ignore */
          }
        }, WS_PING_MS)
      }
      ws.onclose = (e) => {
        if (stopped) return
        wsRef.current = null
        window.clearInterval(pingTimer)
        if (e.code >= 4400 && e.code < 4500) {
          setHere(NOBODY)
          if (e.code !== SIGNED_OUT || !worked) return end()
          // Signed out, or only a new session after a change of password. One
          // question tells: a 401 leads to the sign-in page (lib/api.ts).
          worked = false
          void beat().then((ok) => (ok ? connect() : end()))
          return
        }
        // Lost (or never got) the socket → degrade to polling. One that did
        // work (the server restarted, a laptop slept) is worth trying again.
        startPolling()
        if (worked) retryTimer = window.setTimeout(connect, WS_RETRY_MS)
      }
      // onerror is always followed by onclose, which handles fallback.
    }
    connect()

    return () => {
      stopped = true
      window.removeEventListener("pagehide", leave)
      window.clearInterval(pingTimer)
      window.clearTimeout(retryTimer)
      wsRef.current = null
      if (ws && ws.readyState <= WebSocket.OPEN) ws.close()
      stopPolling()
    }
  }, [objectType, objectId])

  // A viewing→editing switch: tell an open socket immediately (the polling path
  // reads modeRef on its next beat).
  useEffect(() => {
    const ws = wsRef.current
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify({ type: "mode", mode }))
      } catch {
        /* ignore */
      }
    }
  }, [mode])

  return here
}
