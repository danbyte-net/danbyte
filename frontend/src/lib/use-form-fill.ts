import { useCallback, useEffect, useRef, useState } from "react"

import type { RefInfo } from "@/components/filter-expression"

/** What the assistant wrote for a form: its body, with how to draw what it names. */
export interface FormDraft {
  body: Record<string, unknown>
  refs: Record<string, RefInfo>
}

/** A tag the rule should set and that isn't there yet. */
export interface NewTag {
  name: string
  /** Where it goes: `tag_ids` of a step, `fail_tag_ids` or `pass_tag_ids`. */
  field: string
  step: number | null
}

export interface Filled {
  text: string
  /** Answers to a question it asked, to click. */
  choices: string[]
  /** Null when it changed nothing. */
  body: FormDraft["body"] | null
  refs: FormDraft["refs"]
  new_tags?: NewTag[]
  /** The person may make them. */
  may_add_tags?: boolean
}

interface Frame {
  t: string
  n?: number
  m?: string
}

/** For the next question: the form can't show a tag that isn't there. */
const notMade = (got: Filled) =>
  [...new Set((got.new_tags ?? []).map((t) => t.name))]
    .map((n) => `The tag "${n}" wasn't there yet.`)
    .join(" ")

const LOST = "The connection was lost."
/** Earlier questions that go along, so "also in VLAN 20" is understood. */
const MAX_SAID = 6

/** Asks the assistant to write into a form. The socket is the chat's; it opens with
 * the first question and stays until the page is left. */
export function useFormFill({
  form,
  id,
  onFilled,
}: {
  form: string
  id?: string
  onFilled: (got: Filled, sent: Record<string, unknown>) => void
}) {
  const [step, setStep] = useState<string | null>(null)
  const [error, setError] = useState("")
  const socket = useRef<WebSocket | null>(null)
  const said = useRef<{ asked: string; answer: string }[]>([])
  // The question that runs; an answer to another one is not taken.
  const running = useRef<{
    n: number
    text: string
    values: Record<string, unknown>
  } | null>(null)
  const last = useRef(0)
  const filled = useRef(onFilled)
  useEffect(() => {
    filled.current = onFilled
  })

  const fail = useCallback((message: string) => {
    if (!running.current) return
    running.current = null
    setStep(null)
    setError(message)
  }, [])

  const open = useCallback(() => {
    const have = socket.current
    if (have && have.readyState <= WebSocket.OPEN) return have
    const proto = window.location.protocol === "https:" ? "wss" : "ws"
    const ws = new WebSocket(`${proto}://${window.location.host}/ws/chat/`)
    socket.current = ws
    ws.onmessage = (event) => {
      let frame: Frame
      try {
        frame = JSON.parse(event.data as string) as Frame
      } catch {
        return
      }
      if (frame.t === "error") {
        fail(frame.m ?? LOST)
        return
      }
      const now = running.current
      if (!now || frame.n !== now.n) return
      if (frame.t === "step") setStep(frame.m ?? "")
      if (frame.t === "failed") fail(frame.m ?? LOST)
      if (frame.t === "filled") {
        const got = frame as unknown as Filled
        running.current = null
        setStep(null)
        said.current = [
          ...said.current,
          {
            asked: now.text,
            answer: [got.text, notMade(got)].join(" ").trim(),
          },
        ].slice(-MAX_SAID)
        filled.current(got, now.values)
      }
    }
    ws.onclose = () => {
      if (socket.current === ws) fail(LOST)
    }
    return ws
  }, [fail])

  useEffect(
    () => () => {
      running.current = null
      socket.current?.close()
    },
    []
  )

  const ask = useCallback(
    (text: string, values: Record<string, unknown>) => {
      const n = ++last.current
      running.current = { n, text, values }
      setError("")
      setStep("Connecting")
      const ws = open()
      const send = () =>
        ws.send(
          JSON.stringify({
            t: "fill",
            n,
            form,
            id: id ?? "",
            text,
            values,
            said: said.current,
          })
        )
      if (ws.readyState === WebSocket.OPEN) send()
      else
        ws.addEventListener("open", () => running.current?.n === n && send(), {
          once: true,
        })
    },
    [form, id, open]
  )

  const stop = useCallback(() => {
    running.current = null
    setStep(null)
    if (socket.current?.readyState === WebSocket.OPEN)
      socket.current.send(JSON.stringify({ t: "stop" }))
  }, [])

  return { step, error, ask, stop }
}

/** Empty, null and off read the same; numbers and ids may come as text. */
function plain(v: unknown): unknown {
  if (v === undefined || v === null || v === "" || v === false) return null
  if (typeof v === "number") return String(v)
  if (Array.isArray(v)) return v.length ? v.map(plain) : null
  if (typeof v === "object")
    return Object.fromEntries(
      Object.entries(v)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([k, x]) => [k, plain(x)])
        .filter(([, x]) => x !== null)
    )
  return v
}

/** What a draft changes against the form it was made from. The rest stays as it is,
 * also what was typed while it worked. */
export function changedBy(
  body: Record<string, unknown>,
  sent: Record<string, unknown>
): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(body).filter(
      ([k, v]) => JSON.stringify(plain(v)) !== JSON.stringify(plain(sent[k]))
    )
  )
}
