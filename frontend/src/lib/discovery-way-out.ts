import type { DiscoveryWhy as Why } from "@/lib/api"

/** Where a way out leads. */
export type WayOutLink =
  | "setting"
  | "deny"
  | "children"
  | "engines"
  | "jobs"
  | "scheduled"
  | "services"
  | "docs"

export interface WayOut {
  /** What to do, in a sentence or two. */
  text: string
  links: WayOutLink[]
  /** To run on the Danbyte server, as its service user. */
  command?: string
}

/** What the reader may do about it. */
export interface Hands {
  /** This tenant's settings. */
  settings: boolean
  /** View the deny subnets. */
  deny: boolean
  /** View the monitoring engines. */
  engines: boolean
  jobs: boolean
}

/**
 * What to do about a reason that discovery can't run. Who can't do it is told
 * whom to ask. Of the two that are mended on the server, only administrators
 * of the installation get a `restart` from it, and so the technical half.
 */
export function wayOut(why: Why, can: Hands): WayOut {
  const ask = (what: string): WayOut => ({
    text: `Ask your administrator to ${what}.`,
    links: [],
  })
  switch (why.code) {
    case "off":
      return can.settings
        ? { text: "Turn on Find new addresses.", links: ["setting"] }
        : ask("turn on address discovery")
    case "no_addresses":
      return { text: "Turn auto-discover off for this prefix.", links: [] }
    case "too_large":
      return can.settings && why.limit_is_set
        ? {
            text: "Allow larger prefixes, or discover its child prefixes.",
            links: ["setting", "children"],
          }
        : { text: "Discover its child prefixes.", links: ["children"] }
    case "denied":
      return can.deny
        ? { text: "Change or delete the deny subnet.", links: ["deny"] }
        : ask("change the deny subnet")
    case "outpost_down":
      return can.engines
        ? {
            text: "Start the Outpost, or check its connection.",
            links: ["engines"],
          }
        : ask("check the Outpost")
    case "outpost_ssh":
      return can.engines
        ? {
            text: "Let the Danbyte server or another Outpost monitor this prefix.",
            links: ["engines"],
          }
        : ask("choose another Outpost for this prefix")
    case "outpost_old":
      return can.engines
        ? { text: "Update the Outpost.", links: ["engines"] }
        : ask("update the Outpost")
    case "job_switched":
      return can.jobs
        ? { text: "Turn it on under Jobs › Scheduled.", links: ["scheduled"] }
        : ask("turn on the job Discover addresses")
    case "job_off":
    case "scheduler_down": {
      const off = why.code === "job_off"
      if (!why.restart)
        return ask(off ? "turn on the discovery job" : "start the scheduler")
      return {
        text: off
          ? "Remove discover from DANBYTE_SCHEDULER_OFF in .env, then restart Danbyte."
          : "Start danbyte-scheduler.",
        links: why.services ? ["docs", "services"] : ["docs"],
        command: why.restart,
      }
    }
    default:
      return can.jobs
        ? { text: "Read its message on the Jobs page.", links: ["jobs"] }
        : ask("look at the Jobs page")
  }
}
