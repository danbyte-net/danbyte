import type { StreamParser, StringStream } from "@codemirror/language"

// Line tokenizers for network operating system configs. Like the other
// viewer modes they read one token per call with anchored regexes, so a
// long running config costs one pass. Style names are @lezer/highlight tag
// names, plus `address` from highlight.ts's token table.

const IPV4 = /^\d{1,3}(?:\.\d{1,3}){3}(?:\/\d{1,2})?$/
const NUMBER = /^-?\d+(?:\.\d+)?$/
const HEX_GROUP = /^[0-9a-fA-F]{1,4}$/
const MAC =
  /^(?:[0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5}|[0-9a-fA-F]{4}(?:\.[0-9a-fA-F]{4}){2})$/

function isIpv6(word: string): boolean {
  const slash = word.indexOf("/")
  let addr = word
  if (slash >= 0) {
    if (!/^\d{1,3}$/.test(word.slice(slash + 1))) return false
    addr = word.slice(0, slash)
  }
  const parts = addr.split(":")
  if (parts.length < 3 || parts.length > 9) return false
  let empty = 0
  for (let i = 0; i < parts.length; i++) {
    const p = parts[i]
    if (p === "") {
      empty++
      continue
    }
    if (i === parts.length - 1 && IPV4.test(p)) continue
    if (!HEX_GROUP.test(p)) return false
  }
  return empty <= 3 && !(empty > 0 && !addr.includes("::"))
}

/** `address` for IPv4/IPv6 addresses, prefixes and MACs, `number` for
 * numbers, else null. */
export function valueStyle(word: string): string | null {
  if (IPV4.test(word) || isIpv6(word) || MAC.test(word)) return "address"
  if (NUMBER.test(word)) return "number"
  return null
}

function readQuoted(stream: StringStream, quote: string): boolean {
  // Opening quote consumed. True when the closing quote was found.
  let ch: string | void
  while ((ch = stream.next()) != null) {
    if (ch === "\\") stream.next()
    else if (ch === quote) return true
  }
  return false
}

const WORD = /^[^\s"'{};[\]=]+/

// ─── Cisco IOS / IOS-XE / NX-OS / Arista EOS ─────────────────────────────
const CISCO_IFACE =
  /^(?:(?:GigabitEthernet|TenGigabitEthernet|TwentyFiveGigE|TwentyFiveGigabitEthernet|FortyGigabitEthernet|HundredGigE|HundredGigabitEthernet|FastEthernet|Ethernet|TwoGigabitEthernet|FiveGigabitEthernet|AppGigabitEthernet|Port-channel|port-channel|Loopback|loopback|Vlan|vlan|Tunnel|Management|mgmt|BDI|nve|Serial|Dialer|Virtual-Template|BVI|Bundle-Ether|Cellular|Wlan-GigabitEthernet|Vxlan)[\d/.:]*\d|(?:Gi|Te|Fa|Fo|Hu|Twe|Tw|Po|Lo|Et|Eth|Vl|Tu)\d+(?:[/.:]\d+)*)$/

const CISCO_TEXT_REST = new Set(["description", "remark", "alias"])

interface CiscoState {
  first: boolean
  /** The rest of the line is free text (description, remark). */
  rest: boolean
  /** Inside a banner: its closing delimiter. */
  banner: string | null
  /** The line started `banner <kind>`: the next token is the delimiter. */
  bannerNext: boolean
  words: number
}

export const ciscoParser: StreamParser<CiscoState> = {
  name: "cisco",
  startState: () => ({
    first: true,
    rest: false,
    banner: null,
    bannerNext: false,
    words: 0,
  }),
  token(stream, s) {
    if (s.banner !== null) {
      const at = stream.string.indexOf(s.banner, stream.pos)
      if (at >= 0) {
        if (at > stream.pos) {
          stream.pos = at
          return "string"
        }
        stream.pos += s.banner.length
        s.banner = null
        return "meta"
      }
      stream.skipToEnd()
      return "string"
    }
    if (stream.sol()) {
      s.first = true
      s.rest = false
      s.bannerNext = false
      s.words = 0
    }
    if (stream.eatSpace()) return null
    if (s.rest) {
      stream.skipToEnd()
      return "string"
    }
    const ch = stream.peek()!
    if (s.first && ch === "!") {
      stream.skipToEnd()
      return "comment"
    }
    if (s.bannerNext) {
      s.bannerNext = false
      const delim = stream.match(/^\^C/) ? "^C" : (stream.next() as string)
      const close = stream.string.indexOf(delim, stream.pos)
      if (close >= 0) {
        // A one-line banner: `banner motd ^Chello^C`.
        s.rest = false
        stream.pos = close + delim.length
        return "string"
      }
      s.banner = delim
      return "meta"
    }
    if (ch === '"') {
      stream.next()
      readQuoted(stream, '"')
      return "string"
    }
    if (!stream.match(WORD)) {
      stream.next()
      return null
    }
    const w = stream.current()
    const first = s.first
    s.first = false
    s.words++
    if (first) {
      if (w === "no" || w === "default") return "modifier"
      if (CISCO_TEXT_REST.has(w)) s.rest = true
      return "keyword"
    }
    if (s.words === 2 && stream.string.trimStart().startsWith("banner ")) {
      s.bannerNext = true
      return "keyword"
    }
    if (s.words === 2 && stream.string.trimStart().startsWith("no ")) {
      if (CISCO_TEXT_REST.has(w)) s.rest = true
      return "keyword"
    }
    if (CISCO_IFACE.test(w)) return "typeName"
    return valueStyle(w)
  },
}

// ─── Juniper Junos ─────────────────────────────────────────────────────────
const JUNOS_COMMANDS = new Set([
  "set",
  "delete",
  "deactivate",
  "activate",
  "edit",
  "top",
  "up",
  "insert",
  "rename",
  "annotate",
  "protect",
  "unprotect",
  "replace",
  "copy",
  "wildcard",
])
const JUNOS_IFACE =
  /^(?:(?:ge|xe|et|fe|so|at|t1|e1|gr|ip|lt|mt|st|vt|ms|sp|pp|mge)-\d+\/\d+\/\d+(?::\d+)?|ae\d+|reth\d+|lo\d+|irb|vlan|em\d+|fxp\d+|me\d+|vme|fab\d+|st0)(?:\.\d+)?$/

interface JunosState {
  comment: boolean
  first: boolean
}

export const junosParser: StreamParser<JunosState> = {
  name: "junos",
  startState: () => ({ comment: false, first: true }),
  token(stream, s) {
    if (s.comment) {
      if (stream.eatSpace()) return null
      if (stream.skipTo("*/")) {
        stream.pos += 2
        s.comment = false
      } else stream.skipToEnd()
      return "comment"
    }
    if (stream.sol()) s.first = true
    if (stream.eatSpace()) return null
    const ch = stream.peek()!
    if (ch === "#") {
      stream.skipToEnd()
      return "comment"
    }
    if (stream.match("/*")) {
      s.comment = true
      if (stream.skipTo("*/")) {
        stream.pos += 2
        s.comment = false
      } else stream.skipToEnd()
      return "comment"
    }
    if (ch === "{" || ch === "}") {
      stream.next()
      s.first = true
      return "bracket"
    }
    if (ch === ";") {
      stream.next()
      s.first = true
      return "punctuation"
    }
    if (ch === "[" || ch === "]") {
      stream.next()
      return "bracket"
    }
    if (ch === '"') {
      stream.next()
      readQuoted(stream, '"')
      return "string"
    }
    if (stream.match(/^(?:inactive|protect|replace):/)) return "modifier"
    if (!stream.match(WORD)) {
      stream.next()
      return null
    }
    const w = stream.current()
    const first = s.first
    s.first = false
    if (first && JUNOS_COMMANDS.has(w)) {
      s.first = false
      return w === "delete" || w === "deactivate" ? "modifier" : "keyword"
    }
    if (JUNOS_IFACE.test(w)) return "typeName"
    const value = valueStyle(w)
    if (value) return value
    // A stanza or statement name: the first word of a hierarchy line, or a
    // word followed by an opening brace.
    if (first || /^\s*\{/.test(stream.string.slice(stream.pos)))
      return "propertyName"
    return null
  },
}

// ─── Fortinet FortiOS ────────────────────────────────────────────────────
const FORTI_COMMANDS = new Set([
  "config",
  "edit",
  "set",
  "unset",
  "next",
  "end",
  "append",
  "select",
  "unselect",
  "purge",
  "get",
  "show",
  "delete",
  "rename",
  "move",
  "clone",
  "abort",
])

interface FortiState {
  first: boolean
  /** The command that opened the line. */
  cmd: string
  words: number
  /** A quoted value still open from an earlier line (a certificate). */
  quote: boolean
}

export const fortiosParser: StreamParser<FortiState> = {
  name: "fortios",
  startState: () => ({ first: true, cmd: "", words: 0, quote: false }),
  token(stream, s) {
    if (s.quote) {
      if (readQuoted(stream, '"')) s.quote = false
      return "string"
    }
    if (stream.sol()) {
      s.first = true
      s.cmd = ""
      s.words = 0
    }
    if (stream.eatSpace()) return null
    const ch = stream.peek()!
    if (s.first && ch === "#") {
      stream.skipToEnd()
      return "comment"
    }
    if (ch === '"' || ch === "'") {
      stream.next()
      if (!readQuoted(stream, ch) && ch === '"') s.quote = true
      s.words++
      return "string"
    }
    if (!stream.match(WORD)) {
      stream.next()
      return null
    }
    const w = stream.current()
    s.words++
    if (s.first) {
      s.first = false
      if (FORTI_COMMANDS.has(w)) {
        s.cmd = w
        return w === "unset" || w === "delete" || w === "purge"
          ? "modifier"
          : "keyword"
      }
      return null
    }
    if (s.cmd === "config") return "heading"
    if ((s.cmd === "set" || s.cmd === "unset") && s.words === 2)
      return "propertyName"
    if (w === "enable" || w === "disable") return "bool"
    return valueStyle(w)
  },
}

// ─── MikroTik RouterOS ─────────────────────────────────────────────────
const ROS_COMMANDS = new Set([
  "add",
  "set",
  "remove",
  "print",
  "enable",
  "disable",
  "export",
  "find",
  "edit",
  "move",
  "comment",
  "unset",
  "reset",
  "import",
  "where",
])
const ROS_IFACE =
  /^(?:ether|sfp-sfpplus|sfp28-|sfp|qsfpplus|qsfp28-|combo|wlan|wifi|bond|bridge|vlan|lte|pppoe-out|ovpn-out|wireguard|lo)\d*(?:-\d+)*$/

interface RosState {
  /** The line opened with a `/path`: its words are the path. */
  path: boolean
  /** A `key=` was just read: the next token is its value. */
  value: boolean
}

export const routerosParser: StreamParser<RosState> = {
  name: "routeros",
  startState: () => ({ path: false, value: false }),
  token(stream, s) {
    if (stream.sol()) {
      s.path = false
      s.value = false
    }
    if (stream.eatSpace()) {
      s.value = false
      return null
    }
    const ch = stream.peek()!
    if (stream.sol() && ch === "#") {
      stream.skipToEnd()
      return "comment"
    }
    if (ch === "\\" && stream.match(/^\\\s*$/)) return "operator"
    if (ch === '"') {
      stream.next()
      readQuoted(stream, '"')
      s.value = false
      return "string"
    }
    if (
      ch === "/" &&
      (stream.sol() || /\s/.test(stream.string[stream.pos - 1]))
    ) {
      if (stream.match(/^\/[\w-]*/)) {
        s.path = true
        return "heading"
      }
    }
    if (ch === "=") {
      stream.next()
      s.value = true
      return "operator"
    }
    if (ch === "[" || ch === "]") {
      stream.next()
      return "bracket"
    }
    if (!stream.match(/^[^\s"=[\]]+/)) {
      stream.next()
      return null
    }
    const w = stream.current()
    if (s.value) {
      s.value = false
      if (w === "yes" || w === "no") return "bool"
      if (ROS_IFACE.test(w)) return "typeName"
      return valueStyle(w)
    }
    if (stream.peek() === "=") return "propertyName"
    if (ROS_COMMANDS.has(w)) {
      s.path = false
      return w === "remove" || w === "unset" ? "modifier" : "keyword"
    }
    if (s.path) return "heading"
    if (ROS_IFACE.test(w)) return "typeName"
    return valueStyle(w)
  },
}

// ─── LANCOM LCOS ─────────────────────────────────────────────────────────
// LANconfig's .lcf export and LCOS scripts (.lcs): `(meta)` header lines,
// `[Section]` headers, `key=value` lines, and CLI commands working on
// `/Setup/...` paths.
const LCOS_COMMANDS = new Set([
  "cd",
  "set",
  "add",
  "del",
  "delete",
  "tab",
  "ls",
  "dir",
  "flash",
  "lang",
  "do",
  "show",
  "default",
  "beginscript",
  "exit",
])

interface LancomState {
  first: boolean
  value: boolean
}

export const lancomParser: StreamParser<LancomState> = {
  name: "lancom",
  startState: () => ({ first: true, value: false }),
  token(stream, s) {
    if (stream.sol()) {
      s.first = true
      s.value = false
    }
    if (stream.eatSpace()) return null
    const ch = stream.peek()!
    if (s.first && (ch === "#" || ch === ";")) {
      stream.skipToEnd()
      return "comment"
    }
    if (s.first && ch === "(" && stream.match(/^\(.*\)\s*$/)) return "meta"
    if (s.first && ch === "[" && stream.match(/^\[[^\]]*\]/)) {
      s.first = false
      return "heading"
    }
    if (ch === '"' || ch === "'") {
      stream.next()
      readQuoted(stream, ch)
      s.first = false
      return "string"
    }
    if (ch === "/" && stream.match(/^\/[\w/.-]*/)) {
      s.first = false
      return "heading"
    }
    if (ch === "=" && !s.value) {
      stream.next()
      s.value = true
      return "operator"
    }
    if (!stream.match(/^[^\s"'=]+/)) {
      stream.next()
      return null
    }
    const w = stream.current()
    const first = s.first
    s.first = false
    if (first) {
      if (stream.match(/^\s*=/, false)) return "propertyName"
      if (LCOS_COMMANDS.has(w.toLowerCase())) return "keyword"
    }
    if (/^(?:yes|no|on|off)$/i.test(w)) return "bool"
    return valueStyle(w)
  },
}

// ─── Telling them apart ──────────────────────────────────────────────────
export type NetworkHighlight =
  "cisco" | "junos" | "fortios" | "routeros" | "lancom"

const FORTI_SNIFF =
  /^(?:#config-version=|config (?:system|firewall|vpn|router|user|log|switch-controller|wireless-controller)\b)/m
const ROS_SNIFF =
  /(?:^# .*by RouterOS|^\/(?:ip|ipv6|interface|system|routing|tool|user|queue|snmp|certificate|disk|ppp|container)(?: [\w-]+)*\s*$)/m
const JUNOS_SNIFF =
  /(?:^## Last commit|^(?:set|delete|deactivate) (?:system|interfaces|protocols|security|policy-options|routing-options|firewall|vlans|snmp|routing-instances|chassis|groups|apply-groups)\b|^(?:system|interfaces|protocols|chassis|routing-options|policy-options|security) \{)/m
const CISCO_SNIFF =
  /(?:^Building configuration|^Current configuration ?:|^!Command: show running-config|^boot-start-marker|^service timestamps|^interface (?:(?:Gigabit|TenGigabit|TwentyFiveGig|FortyGigabit|HundredGig|Fast)?Ethernet|Port-channel|port-channel|Loopback|Vlan|Management|mgmt|Tunnel|Serial|BDI|nve)\d)/m
const LANCOM_SNIFF = /(?:^\(LANCOM|^\[LANCOM|^(?:cd|set|add|del) \/Setup\b)/m

/** A network OS named by the text itself, or null. Looks at the head only. */
export function sniffNetwork(text: string): NetworkHighlight | null {
  const head = text.slice(0, 8000)
  if (LANCOM_SNIFF.test(head)) return "lancom"
  if (FORTI_SNIFF.test(head)) return "fortios"
  if (ROS_SNIFF.test(head)) return "routeros"
  if (JUNOS_SNIFF.test(head)) return "junos"
  if (CISCO_SNIFF.test(head)) return "cisco"
  return null
}

export const NETWORK_PARSERS: Record<
  NetworkHighlight,
  StreamParser<unknown>
> = {
  cisco: ciscoParser,
  junos: junosParser,
  fortios: fortiosParser,
  routeros: routerosParser,
  lancom: lancomParser,
}
