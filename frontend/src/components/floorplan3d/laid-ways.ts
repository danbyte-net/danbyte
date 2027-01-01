import { useEffect, useMemo, useState } from "react"

import { idHash } from "./cable-loops"
import { layFaces } from "./way-lay"
import type { LaidWay, LayFace } from "./way-lay"

/**
 * A rack's ways through its managers, laid in a worker (lay-worker): one
 * worker for the page, a rack after another. A job nobody waits for any more
 * is stopped.
 */

export type LaidWays = ReadonlyMap<string, LaidWay>

interface Job {
  faces: LayFace[]
  done: (got: LaidWays) => void
}

let worker: Worker | null = null
let busy: Job | null = null
let line: Job[] = []

function end() {
  if (worker) worker.onmessage = worker.onerror = null
  worker?.terminate()
  worker = null
  busy = null
}

function advance() {
  if (busy) return
  const job = line.shift()
  if (!job) return
  busy = job
  const finish = (got: LaidWays) => {
    busy = null
    job.done(got)
    advance()
  }
  if (!worker)
    try {
      worker = new Worker(new URL("./lay-worker.ts", import.meta.url), {
        type: "module",
      })
    } catch {
      finish(layFaces(job.faces))
      return
    }
  worker.onmessage = (e: MessageEvent<[string, LaidWay][]>) =>
    finish(new Map(e.data))
  worker.onerror = () => {
    end()
    // Without an answer they are drawn as their squared runs.
    finish(new Map())
  }
  worker.postMessage(job.faces)
}

function askToLay(faces: LayFace[], done: Job["done"]): () => void {
  const job: Job = { faces, done }
  line.push(job)
  advance()
  return () => {
    line = line.filter((j) => j !== job)
    if (busy !== job) return
    end()
    advance()
  }
}

/** Racks kept laid out, for when one is near again. */
const KEEP = 12
const kept = new Map<string, LaidWays>()

/** The ports stop arriving first (ms). */
const QUIET_MS = 200

const NONE: LaidWays = new Map()

/** The laid ways of these faces: null until they are first there, then the
 * last ones until the new ones are. */
export function useLaidWays(faces: LayFace[]): LaidWays | null {
  const key = useMemo(() => {
    if (!faces.length) return ""
    const text = JSON.stringify(faces, (_, v: unknown) =>
      typeof v === "number" ? Math.round(v * 20) / 20 : v
    )
    return `${text.length}:${idHash(text)}`
  }, [faces])
  const [ask, setAsk] = useState({ key, faces })
  if (ask.key !== key) setAsk({ key, faces })
  const [laid, setLaid] = useState<LaidWays | null>(null)
  useEffect(() => {
    if (!ask.key) {
      setLaid(null)
      return
    }
    const known = kept.get(ask.key)
    if (known) {
      setLaid(known)
      return
    }
    let stop = () => {}
    const timer = window.setTimeout(() => {
      stop = askToLay(ask.faces, (got) => {
        kept.set(ask.key, got)
        for (const k of kept.keys()) {
          if (kept.size <= KEEP) break
          kept.delete(k)
        }
        setLaid(got)
      })
    }, QUIET_MS)
    return () => {
      window.clearTimeout(timer)
      stop()
    }
  }, [ask])
  return faces.length ? laid : NONE
}
